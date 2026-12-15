import base64
import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass, replace

from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
from opentelemetry.proto.common.v1.common_pb2 import AnyValue

from telemetry import pii

CONTENT_KEYS = frozenset(
    {
        "gen_ai.input.messages",
        "gen_ai.output.messages",
        "gen_ai.system_instructions",
        "gen_ai.tool.call.arguments",
        "gen_ai.tool.call.result",
    }
)
SOURCES = frozenset({"traffic", "assistant"})
STR, INT, BOOL = "string_value", "int_value", "bool_value"
TYPED = {
    "gen_ai.operation.name": ("operation", STR),
    "gen_ai.provider.name": ("provider", STR),
    "gen_ai.request.model": ("request_model", STR),
    "gen_ai.response.model": ("response_model", STR),
    "gen_ai.response.id": ("response_id", STR),
    "gen_ai.usage.input_tokens": ("input_tokens", INT),
    "gen_ai.usage.output_tokens": ("output_tokens", INT),
    "gen_ai.usage.cache_read.input_tokens": ("cache_read_tokens", INT),
    "gen_ai.usage.cache_write.input_tokens": ("cache_write_tokens", INT),
    "gen_ai.conversation.id": ("conversation_id", STR),
    "app.feature": ("feature", STR),
    "app.tenant": ("tenant", STR),
    "app.prompt_version": ("prompt_version", STR),
    "app.turn_index": ("turn_index", INT),
    "app.language": ("language", STR),
    "app.toxic": ("toxic", BOOL),
    "app.redacted": ("redacted", BOOL),
    "app.usage_source": ("usage_source", STR),
}
DEPRECATED_USAGE = {"gen_ai.usage.cache_creation.input_tokens": ("cache_write_tokens", INT)}
STATUS_ERROR = 2
LONG_OUTPUT_TOKENS = 1018
LONG_TURN_INDEX = 8
KEEP_BUCKETS = 20
ATE_ESCAPE = re.compile(r"(?<!\\)((?:\\\\)*)\\(?:u[0-9A-Fa-f]{0,3})?\*{4}")
JSON_COMPACT = {"ensure_ascii": False, "separators": (",", ":")}
SURROGATE_ESCAPE = re.compile(r"\\u[dD][89a-fA-F]")
MAX_DEPTH = 100


@dataclass(frozen=True, slots=True)
class SpanRow:
    stream_offset: int
    trace_id: bytes
    span_id: bytes
    parent_span_id: bytes | None
    name: str
    kind: int
    start_ns: int
    end_ns: int
    status_code: int
    source: str
    replay_run: str | None
    schema_url: str
    operation: str | None = None
    provider: str | None = None
    request_model: str | None = None
    response_model: str | None = None
    response_id: str | None = None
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
    content_bytes: int = 0
    attrs_json: str = "{}"


@dataclass(frozen=True, slots=True)
class PayloadRow:
    stream_offset: int
    trace_id: bytes
    span_id: bytes
    source: str
    attr: str
    content_json: str
    pii_hits: int
    start_ns: int


@dataclass(frozen=True, slots=True)
class Decoded:
    spans: list[SpanRow]
    payloads: list[PayloadRow]
    counts: Counter[str]


def _plain(v: AnyValue) -> object:
    branch = v.WhichOneof("value")
    if branch == "array_value":
        return [_plain(x) for x in v.array_value.values]
    if branch == "kvlist_value":
        return {kv.key: _plain(kv.value) for kv in v.kvlist_value.values}
    if branch == "bytes_value":
        return base64.b64encode(v.bytes_value).decode()
    return None if branch is None else getattr(v, branch)


def _string(v: AnyValue | None) -> str | None:
    return v.string_value if v is not None and v.WhichOneof("value") == STR else None


def _text_bytes(value: object, top: bool = True) -> int:
    if isinstance(value, dict):
        if value.get("type") == "text" and isinstance(value.get("content"), str):
            return len(value["content"].encode())
        return sum(_text_bytes(x, False) for x in value.values())
    if isinstance(value, list):
        return sum(_text_bytes(x, False) for x in value)
    return len(value.encode()) if top and isinstance(value, str) else 0


def _mask(value: object, pats: list[re.Pattern[str]]) -> tuple[object, int]:
    if isinstance(value, str):
        return pii.scan(value, pats)
    if isinstance(value, list):
        pairs = [_mask(x, pats) for x in value]
        return [v for v, _ in pairs], sum(n for _, n in pairs)
    if isinstance(value, dict):
        pairs = {k: _mask(x, pats) for k, x in value.items()}
        return {k: v for k, (v, _) in pairs.items()}, sum(n for _, n in pairs.values())
    return value, 0


def _depth(value: object) -> int:
    deepest, stack = 0, [(value, 1)]
    while stack:
        v, d = stack.pop()
        deepest = max(deepest, d)
        if isinstance(v, dict):
            v = list(v.values())
        if isinstance(v, list):
            stack.extend((x, d + 1) for x in v)
    return deepest


def _landable(value: object, text: str) -> object:
    if SURROGATE_ESCAPE.search(text):
        json.dumps(value, **JSON_COMPACT).encode()
    if _depth(value) > MAX_DEPTH:
        raise ValueError(f"nested deeper than {MAX_DEPTH}")
    return value


def _content(text: str, counts: Counter[str]) -> object:
    try:
        return _landable(json.loads(text), text)
    except (ValueError, RecursionError):
        pass
    try:
        value = _landable(json.loads(ATE_ESCAPE.sub(r"\1****", text)), text)
    except (ValueError, RecursionError):
        counts["content_not_json"] += 1
        return text
    counts["content_mask_repaired"] += 1
    return value


def keep_payload(span: SpanRow) -> bool:
    bucket = int.from_bytes(hashlib.sha256(span.trace_id).digest()[:8], "big") % 100
    return (
        span.source == "assistant"
        or span.status_code == STATUS_ERROR
        or bool(span.redacted)
        or bool(span.toxic)
        or (span.output_tokens or 0) >= LONG_OUTPUT_TOKENS
        or (span.turn_index or 0) >= LONG_TURN_INDEX
        or span.language not in (None, "English")
        or bucket < KEEP_BUCKETS
    )


def decode(body: bytes, offset: int, pats: list[re.Pattern[str]]) -> Decoded:
    req = ExportTraceServiceRequest()
    req.ParseFromString(body)
    spans: list[SpanRow] = []
    payloads: list[PayloadRow] = []
    counts: Counter[str] = Counter()
    for rs in req.resource_spans:
        res = {kv.key: kv.value for kv in rs.resource.attributes}
        source = _string(res.get("service.name"))
        if source not in SOURCES:
            source = "other"
            counts["source_other"] += 1
        replay_run = _string(res.get("app.replay_run"))
        for ss in rs.scope_spans:
            for s in ss.spans:
                counts["spans_decoded"] += 1
                if (
                    len(s.trace_id) != 16
                    or len(s.span_id) != 8
                    or len(s.parent_span_id) not in (0, 8)
                    or not any(s.trace_id)
                    or not any(s.span_id)
                ):
                    counts["spans_invalid"] += 1
                    continue
                typed: dict[str, object] = {}
                legacy: dict[str, object] = {}
                extra: dict[str, object] = {}
                content: dict[str, object] = {}
                for kv in s.attributes:
                    branch = kv.value.WhichOneof("value")
                    if kv.key in CONTENT_KEYS:
                        if branch != STR:
                            content[kv.key] = _plain(kv.value)
                            continue
                        content[kv.key] = _content(kv.value.string_value, counts)
                    elif kv.key in TYPED or kv.key in DEPRECATED_USAGE:
                        column, want = TYPED.get(kv.key) or DEPRECATED_USAGE[kv.key]
                        if branch == want:
                            (typed if kv.key in TYPED else legacy)[column] = getattr(kv.value, want)
                        else:
                            counts["attr_type_errors"] += 1
                    else:
                        extra[kv.key] = _plain(kv.value)
                row = SpanRow(
                    stream_offset=offset,
                    trace_id=s.trace_id,
                    span_id=s.span_id,
                    parent_span_id=s.parent_span_id if any(s.parent_span_id) else None,
                    name=s.name,
                    kind=s.kind,
                    start_ns=s.start_time_unix_nano,
                    end_ns=s.end_time_unix_nano,
                    status_code=s.status.code,
                    source=source,
                    replay_run=replay_run,
                    schema_url=ss.schema_url,
                    content_bytes=sum(_text_bytes(v) for v in content.values()),
                    attrs_json=json.dumps(extra, sort_keys=True, **JSON_COMPACT),
                    **(legacy | typed),
                )
                if keep_payload(row):
                    row = replace(row, payload_kept=True)
                    for attr, value in content.items():
                        masked, hits = _mask(value, pats)
                        payloads.append(
                            PayloadRow(
                                offset,
                                row.trace_id,
                                row.span_id,
                                source,
                                attr,
                                json.dumps(masked, **JSON_COMPACT),
                                hits,
                                row.start_ns,
                            )
                        )
                spans.append(row)
    return Decoded(spans, payloads, counts)
