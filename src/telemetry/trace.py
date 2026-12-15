from collections.abc import Iterable, Sequence
from dataclasses import dataclass, fields, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from telemetry.cost import Price, Usage, bad_usage, call_cost, out_of_range, pick_price

INFERENCE = {"chat", "text_completion", "generate_content"}
ENTRY_SPANS = ("chat_turn", "invoke_agent")
STATUS_ERROR = 2
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


@dataclass(frozen=True)
class SpanRow:
    trace_id: bytes
    span_id: bytes
    name: str
    start_ns: int
    end_ns: int
    source: str
    stream_offset: int = 0
    file_id: int = 0
    parent_span_id: bytes | None = None
    status_code: int = 0
    operation: str | None = None
    provider: str | None = None
    request_model: str | None = None
    response_model: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    cache_read_tokens: int | None = None
    cache_write_tokens: int | None = None
    conversation_id: str | None = None
    feature: str | None = None
    tenant: str | None = None
    prompt_version: str | None = None
    turn_index: int | None = None
    language: str | None = None
    toxic: bool | None = None
    redacted: bool | None = None
    usage_source: str | None = None
    payload_kept: bool = False


COLUMNS = tuple(f.name for f in fields(SpanRow) if f.name != "file_id")


@dataclass(frozen=True)
class Call:
    span_id: bytes
    start_ns: int
    provider: str
    model: str
    usage: Usage
    cost: Decimal | None
    price_id: int | None
    drill: bool


@dataclass(frozen=True)
class TraceResult:
    row: dict
    calls: list[Call]
    last_end_ns: int
    span_conflicts: int
    calls_without_usage: int
    bad_usage_calls: int


def build(spans: Sequence[SpanRow], prices: Sequence[Price]) -> TraceResult:
    kept: dict[bytes, SpanRow] = {}
    conflicts = 0
    for s in sorted(spans, key=lambda s: (s.stream_offset, s.file_id)):
        first = kept.setdefault(s.span_id, s)
        if first is not s and _body(first) != _body(s):
            conflicts += 1
    spans = sorted(kept.values(), key=lambda s: (s.start_ns, s.span_id))
    by_id = {s.span_id: s for s in spans}
    root = next((s for s in spans if s.parent_span_id is None), None)
    entry = root is not None and root.name.startswith(ENTRY_SPANS)
    missing = sum(1 for s in spans if s.parent_span_id and s.parent_span_id not in by_id)

    above_inference = set()
    for s in spans:
        if s.operation in INFERENCE:
            above_inference.update(_ancestors(s, by_id))
    leaves = [s for s in spans if s.operation in INFERENCE and s.span_id not in above_inference]
    calls = [_call(s, prices) for s in leaves]
    bad = sum(1 for c in calls if bad_usage(c.usage))
    calls = [replace(c, usage=Usage(0, 0)) if out_of_range(c.usage) else c for c in calls]
    counted = [c.usage for c in calls]
    first_leaf = leaves[0] if leaves else None

    def attr(name: str, default=None):
        for s in (root, first_leaf):
            if s is not None and getattr(s, name) is not None:
                return getattr(s, name)
        return default

    with_usage = [s for s in leaves if s.input_tokens is not None or s.output_tokens is not None]
    row = dict(
        trace_id=spans[0].trace_id,
        source=(root or spans[0]).source,
        start_at=utc(spans[0].start_ns),
        end_at=utc(max(s.end_ns for s in spans)),
        root_name=root.name if root else None,
        feature=attr("feature", "unknown"),
        tenant=attr("tenant", "unknown"),
        prompt_version=attr("prompt_version", "unknown"),
        conversation_id=attr("conversation_id"),
        turn_index=attr("turn_index"),
        language=attr("language"),
        toxic=attr("toxic"),
        redacted=attr("redacted"),
        provider=_one(c.provider for c in calls),
        model=_one(c.model for c in calls),
        n_spans=len(spans),
        n_calls=len(calls),
        n_tools=sum(1 for s in spans if s.operation == "execute_tool"),
        n_errors=sum(1 for s in spans if s.status_code == STATUS_ERROR),
        orphan_spans=missing if entry else len(spans),
        depth=max(len(_ancestors(s, by_id)) + 1 for s in spans),
        input_tokens=sum(u.input for u in counted),
        output_tokens=sum(u.output for u in counted),
        cache_read_tokens=sum(u.cache_read for u in counted),
        cache_write_tokens=sum(u.cache_write for u in counted),
        max_call_output_tokens=max((u.output for u in counted), default=0),
        cost_usd=sum((c.cost for c in calls if c.cost is not None), Decimal(0)),
        unpriced_calls=sum(1 for c in calls if c.cost is None),
        drill_priced=any(c.drill for c in calls),
        usage_source=_one((s.usage_source or "unknown" for s in with_usage), "none"),
        payload_kept=any(s.payload_kept for s in spans),
        first_file_id=min(s.file_id for s in spans),
        last_file_id=max(s.file_id for s in spans),
    )
    end_ns = max(s.end_ns for s in spans)
    return TraceResult(row, calls, end_ns, conflicts, len(leaves) - len(with_usage), bad)


def _body(s: SpanRow) -> SpanRow:
    return replace(s, stream_offset=0, file_id=0)


def _ancestors(s: SpanRow, by_id: dict[bytes, SpanRow]) -> list[bytes]:
    seen: list[bytes] = []
    while s.parent_span_id in by_id and s.parent_span_id not in seen:
        seen.append(s.parent_span_id)
        s = by_id[s.parent_span_id]
    return seen


def _call(s: SpanRow, prices: Sequence[Price]) -> Call:
    provider = s.provider or "unknown"
    model = s.response_model or s.request_model or "unknown"
    usage = Usage(
        s.input_tokens or 0,
        s.output_tokens or 0,
        s.cache_read_tokens or 0,
        s.cache_write_tokens or 0,
    )
    price = pick_price(prices, provider, model, s.start_ns, usage.input)
    cost = call_cost(usage, price) if price else None
    return Call(
        s.span_id,
        s.start_ns,
        provider,
        model,
        usage,
        cost,
        price.price_id if price else None,
        bool(price and price.drill and cost is not None),
    )


def _one(values: Iterable[str], empty: str = "unknown") -> str:
    distinct = set(values)
    return distinct.pop() if len(distinct) == 1 else ("mixed" if distinct else empty)


def utc(ns: int) -> datetime:
    return EPOCH + timedelta(microseconds=ns // 1000)
