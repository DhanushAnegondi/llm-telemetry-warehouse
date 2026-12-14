import os
import sys
from datetime import UTC, datetime, timedelta

from common import make_span, post, read_stream, request, spans_of
from google.protobuf.json_format import MessageToDict

EMAIL = "jane.doe@example.com"
PHONE = "+1 415-555-0132"


def main() -> int:
    since = datetime.now(UTC) - timedelta(seconds=2)
    trace_id = os.urandom(16)
    messages = [
        {"role": "user", "parts": [{"type": "text", "content": f"mail {EMAIL} or call {PHONE}"}]}
    ]
    attrs = {
        "gen_ai.input.messages": messages,
        "app.note": f"plain string {EMAIL}",
        "app.keep": "hello world",
        "x.map": {"content": f"mail {EMAIL}"},
        "x.strs": [f"mail {EMAIL}"],
        "gen_ai.usage.input_tokens": 105,
    }
    status = post(request([make_span(trace_id, os.urandom(8), "chat gpt-4", attrs)]))
    print("http status", status)
    got = [s for _, b in read_stream(since=since) for s in spans_of(b) if s.trace_id == trace_id]
    print("spans found on otlp_spans", len(got))
    if len(got) != 1:
        return 1
    print(MessageToDict(got[0])["attributes"])
    for kv in got[0].attributes:
        leaked = EMAIL.encode() in kv.value.SerializeToString()
        print("LEAK" if leaked else "clean", kv.key, kv.value.WhichOneof("value"))
    raw = got[0].SerializeToString()
    by_key = {kv.key: kv.value for kv in got[0].attributes}
    checks = {
        "email absent": EMAIL.encode() not in raw,
        "phone absent": b"415-555-0132" not in raw,
        "mask present": b"***" in raw,
        "messages still array": by_key["gen_ai.input.messages"].WhichOneof("value")
        == "array_value",
        "plain string masked": EMAIL not in by_key["app.note"].string_value,
        "clean string kept": by_key["app.keep"].string_value == "hello world",
        "int kept": by_key["gen_ai.usage.input_tokens"].int_value == 105,
    }
    for name, ok in checks.items():
        print("PASS" if ok else "FAIL", name)
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
