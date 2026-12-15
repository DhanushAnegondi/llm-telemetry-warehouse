import json
import time
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.trace import NonRecordingSpan, SpanContext, SpanKind, TraceFlags
from scripts.drills.common import dev_conn, eq

import genai
from assistant.agent import MODEL, cost_usd

NAME = "Late child span"
POLL_S = 5
SOURCE = "drill"
LANDED_AS = "other"
USAGE = {"input_tokens": 1000, "output_tokens": 100}
MARKER_AFTER_NS = 1_000_000_000
TRACE_SQL = "select revision, n_calls, cost_usd, hour from mart.trace where trace_id = %s"


def checks(revision, n_calls, cost, want_cost, late_spans, hour_calls=2):
    return [
        eq("revision", 2, revision),
        eq("n_calls", 2, n_calls),
        eq("cost_usd_both_calls", want_cost, cost),
        eq("late_spans", 1, late_spans),
        eq("cost_hourly_calls", 2, hour_calls),
    ]


def priced_from_log(log: Path, trace_hex: str) -> Decimal:
    lines = (json.loads(x) for x in log.read_text().splitlines())
    return sum((cost_usd(x["usage"]) for x in lines if x["trace_id"] == trace_hex), Decimal(0))


def _chat(producer, log: Path, start_ns: int) -> None:
    with genai.chat_span(producer, MODEL, "anthropic", start_ns) as span:
        genai.record_usage(
            span,
            uncached_input_tokens=USAGE["input_tokens"],
            output_tokens=USAGE["output_tokens"],
            cache_read=0,
            cache_write=0,
        )
        ctx = span.get_span_context()
    line = {"trace_id": f"{ctx.trace_id:032x}", "span_id": f"{ctx.span_id:016x}", "usage": USAGE}
    with log.open("a", encoding="utf-8") as f:
        f.write(json.dumps(line) + "\n")


def produce(
    log: Path,
    new_producer: Callable[[], genai.Producer],
    t0_ns: int,
    wait_closed: Callable[[str], None],
) -> str:
    """Chat 1 and the end marker go out first; chat 2 follows once wait_closed returns."""
    root_attrs = {"gen_ai.operation.name": "invoke_agent", "gen_ai.agent.name": "ltw-drill"}
    first = new_producer()
    with genai.span(
        first, "invoke_agent ltw-drill", SpanKind.INTERNAL, t0_ns,
        attributes=root_attrs,
    ) as root:  # fmt: skip
        root_ctx = root.get_span_context()
        _chat(first, log, t0_ns + 1)
    genai.end_of_run(first, t0_ns + MARKER_AFTER_NS, 1)
    trace_hex = f"{root_ctx.trace_id:032x}"
    wait_closed(trace_hex)
    parent = NonRecordingSpan(
        SpanContext(root_ctx.trace_id, root_ctx.span_id, True, TraceFlags(TraceFlags.SAMPLED))
    )
    second = new_producer()
    with trace.use_span(parent):
        _chat(second, log, t0_ns + 2)
    genai.shutdown(second)
    return trace_hex


def _poll(conn, trace_hex: str, revision: int, settle_s: int):
    deadline = time.monotonic() + settle_s
    while True:
        row = conn.execute(TRACE_SQL, (bytes.fromhex(trace_hex),)).fetchone()
        if row and row[0] >= revision:
            return row
        if time.monotonic() > deadline:
            return None
        time.sleep(POLL_S)


def _late_spans(conn) -> int:
    (late,) = conn.execute(
        "select coalesce(sum(value), 0) from ops.metric where name = 'late_spans'"
    ).fetchone()
    return int(late)


def run(args):
    log = Path(args.log)
    log.parent.mkdir(parents=True, exist_ok=True)
    with dev_conn() as conn:
        before = _late_spans(conn)

        def wait_closed(trace_hex: str) -> None:
            if _poll(conn, trace_hex, 1, args.settle) is None:
                raise TimeoutError(f"trace {trace_hex} not closed in {args.settle} s")

        trace_hex = produce(
            log, lambda: genai.setup(SOURCE, OTLPSpanExporter()), time.time_ns(), wait_closed
        )
        row = _poll(conn, trace_hex, 2, args.settle)
        if row is None:
            return [eq("revision", 2, "no restatement in settle window")]
        revision, n_calls, cost, hour = row
        (hour_calls,) = conn.execute(
            "select coalesce(sum(calls), 0) from mart.cost_hourly where source = %s and hour = %s",
            (LANDED_AS, hour),
        ).fetchone()
        late = _late_spans(conn) - before
    return checks(revision, n_calls, cost, priced_from_log(log, trace_hex), late, int(hour_calls))
