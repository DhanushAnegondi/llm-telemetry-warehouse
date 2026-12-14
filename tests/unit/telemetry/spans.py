from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
from opentelemetry.proto.common.v1.common_pb2 import AnyValue, KeyValue
from opentelemetry.proto.trace.v1.trace_pb2 import Span

SCHEMA_URL = "https://opentelemetry.io/schemas/semconv-genai-dev/0.1.0-dev"
TRACE_A = bytes.fromhex("16c294c99e6b7e563b9fd41a2ed5df70")
ROOT_A = bytes.fromhex("9032e7b42f3a8aaa")
CHAT_A = bytes.fromhex("64aa0e73d3b809a5")
TRACE_B = bytes.fromhex("0b" * 16)
CHAT_B = bytes.fromhex("0c" * 8)
EOR_B = bytes.fromhex("0d" * 8)
H05 = 1_708_148_591_000_000_000
H06 = 1_708_149_600_000_000_000
S = 1_000_000_000


def kv(key, value):
    if isinstance(value, bool):
        return KeyValue(key=key, value=AnyValue(bool_value=value))
    if isinstance(value, int):
        return KeyValue(key=key, value=AnyValue(int_value=value))
    return KeyValue(key=key, value=AnyValue(string_value=value))


def span(trace, sid, name, start, end, attrs=None, parent=b"", kind=3, status=0):
    s = Span(
        trace_id=trace,
        span_id=sid,
        parent_span_id=parent,
        name=name,
        kind=kind,
        start_time_unix_nano=start,
        end_time_unix_nano=end,
        attributes=[kv(k, v) for k, v in (attrs or {}).items()],
    )
    s.status.code = status
    return s


def request(*groups):
    req = ExportTraceServiceRequest()
    for service, spans in groups:
        rs = req.resource_spans.add()
        rs.resource.attributes.append(kv("service.name", service))
        ss = rs.scope_spans.add(schema_url=SCHEMA_URL)
        ss.scope.name = "ltw.genai"
        ss.spans.extend(spans)
    return req.SerializeToString()


A_ROOT = span(
    TRACE_A,
    ROOT_A,
    "chat_turn",
    H05,
    H05 + 3 * S,
    {
        "app.feature": "wildchat-gpt35",
        "gen_ai.usage.input_tokens": "7",
        "zeta.extra": 5,
        "alpha.flag": True,
    },
    kind=2,
)
A_CHAT = span(
    TRACE_A,
    CHAT_A,
    "chat gpt-3.5-turbo-0125",
    H05,
    H05 + 2 * S,
    {
        "gen_ai.operation.name": "chat",
        "gen_ai.provider.name": "openai",
        "gen_ai.request.model": "gpt-3.5-turbo-0125",
        "gen_ai.usage.input_tokens": 105,
        "gen_ai.usage.output_tokens": 46,
        "app.turn_index": 2,
        "app.language": "English",
        "app.toxic": False,
        "app.redacted": False,
        "gen_ai.input.messages": '[{"role":"user","parts":[{"type":"text","content":"héllo"}]}]',
        "gen_ai.output.messages": (
            '[{"role":"assistant","parts":[{"type":"text","content":"world"}]}]'
        ),
    },
    parent=ROOT_A,
)
BAD_ID = span(TRACE_A, bytes(8), "chat", H05, H05)
B_CHAT = span(
    TRACE_B,
    CHAT_B,
    "chat claude-haiku-5-5",
    H06,
    H06 + S,
    {
        "gen_ai.request.model": "claude-haiku-5-5",
        "gen_ai.usage.output_tokens": 12,
        "gen_ai.input.messages": (
            '[{"role":"user","parts":[{"type":"text","content":"mail bob@example.com please"}]}]'
        ),
        "gen_ai.output.messages": (
            '[{"role":"assistant","parts":[{"type":"text","content":"done"}]}]'
        ),
        "gen_ai.system_instructions": "be brief {",
    },
)
B_EOR = span(TRACE_B, EOR_B, "ltw.end_of_run", H06 + 5 * S, H06 + 5 * S, kind=1)

MSG_A = request(("traffic", [A_ROOT, A_CHAT, BAD_ID]))
MSG_B = request(("assistant", [B_CHAT, B_EOR]), ("traffic", [A_CHAT]))
GARBAGE = b"\n\xff"
