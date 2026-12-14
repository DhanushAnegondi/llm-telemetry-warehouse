import contextvars
import hashlib
import logging
import sys
from datetime import UTC, datetime, timedelta

from common import post, read_stream
from opentelemetry.exporter.otlp.proto.common.trace_encoder import encode_spans
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.sdk.trace.id_generator import IdGenerator

TURN = contextvars.ContextVar("turn")
STEM = contextvars.ContextVar("stem")


def trace_bytes(turn_id):
    return hashlib.sha256(f"wildchat-1m:{turn_id}".encode()).digest()[:16]


def span_bytes(trace, stem):
    return hashlib.sha256(trace + stem.encode()).digest()[:8]


class ReplayIds(IdGenerator):
    def generate_trace_id(self):
        return int.from_bytes(trace_bytes(TURN.get()), "big")

    def generate_span_id(self):
        return int.from_bytes(span_bytes(trace_bytes(TURN.get()), STEM.get()), "big")


class Warnings(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lines = []

    def emit(self, record):
        self.lines.append(record.getMessage())


def main() -> int:
    warned = Warnings()
    logging.getLogger("opentelemetry").addHandler(warned)
    exporter = InMemorySpanExporter()
    provider = TracerProvider(id_generator=ReplayIds())
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    tracer = provider.get_tracer("s5")
    messages = [{"role": "user", "parts": [{"type": "text", "content": "hi there"}]}]
    TURN.set(2317246)
    STEM.set("chat_turn")
    with tracer.start_as_current_span("chat_turn"):
        STEM.set("chat")
        with tracer.start_as_current_span("chat gpt-3.5") as leaf:
            leaf.set_attribute("gen_ai.input.messages", messages)
            leaf.set_attribute("gen_ai.request.model", "gpt-3.5-turbo-0125")
    done = {s.name: s for s in exporter.get_finished_spans()}
    trace = trace_bytes(2317246)
    leaf_span = next(s for s in done.values() if s.name.startswith("chat "))
    root_span = done["chat_turn"]
    ids_ok = all(
        (sp.context.trace_id.to_bytes(16, "big") == trace) for sp in (leaf_span, root_span)
    ) and (
        root_span.context.span_id.to_bytes(8, "big") == span_bytes(trace, "chat_turn")
        and leaf_span.context.span_id.to_bytes(8, "big") == span_bytes(trace, "chat")
    )
    print("root span id", root_span.context.span_id.to_bytes(8, "big").hex())
    print("expected     ", span_bytes(trace, "chat_turn").hex())
    print("leaf span id ", leaf_span.context.span_id.to_bytes(8, "big").hex())
    print("expected     ", span_bytes(trace, "chat").hex())
    print("leaf parent is root", leaf_span.parent.span_id == done["chat_turn"].context.span_id)
    print("sdk attributes kept", dict(leaf_span.attributes))
    print("sdk warnings", warned.lines)
    req = encode_spans(exporter.get_finished_spans())
    encoded = {
        kv.key: kv.value.WhichOneof("value")
        for rs in req.resource_spans
        for ss in rs.scope_spans
        for s in ss.spans
        for kv in s.attributes
        if s.name.startswith("chat ")
    }
    print("encoded attribute kinds", encoded)
    since = datetime.now(UTC) - timedelta(seconds=2)
    print("http status", post(req))
    got = read_stream(since=since)
    mine = [(h, b) for h, b in got if trace in b]
    print("messages with our trace id", len(mine))
    for headers, _body in mine:
        print("headers", headers, "offset type", type(headers.get("x-stream-offset")).__name__)
    checks = {
        "ids equal formula": ids_ok,
        "attribute is array_value": encoded.get("gen_ai.input.messages") == "array_value",
        "x-stream-offset int header": bool(mine)
        and isinstance(mine[0][0].get("x-stream-offset"), int),
    }
    for name, ok in checks.items():
        print("PASS" if ok else "FAIL", name)
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
