import json
import os
import sys
from datetime import UTC, datetime, timedelta

from common import make_span, post, read_stream, request, spans_of

EMAIL = "jane.doe@example.com"
PHONE = "+1 415-555-0132"


def main() -> int:
    since = datetime.now(UTC) - timedelta(seconds=2)
    trace_id = os.urandom(16)
    user = [{"role": "user", "parts": [{"type": "text", "content": f"mail {EMAIL} call {PHONE}"}]}]
    reply = [{"role": "assistant", "parts": [{"type": "text", "content": f"noted {EMAIL}"}]}]
    attrs = {
        "gen_ai.input.messages": json.dumps(user),
        "gen_ai.output.messages": json.dumps(reply),
        "gen_ai.usage.input_tokens": 105,
    }
    print("http status", post(request([make_span(trace_id, os.urandom(8), "chat gpt-4", attrs)])))
    got = [s for _, b in read_stream(since=since) for s in spans_of(b) if s.trace_id == trace_id]
    print("spans found on otlp_spans", len(got))
    if len(got) != 1:
        return 1
    by_key = {kv.key: kv.value for kv in got[0].attributes}
    for key in ("gen_ai.input.messages", "gen_ai.output.messages"):
        print(key, "=", by_key[key].string_value)
    raw = got[0].SerializeToString()
    checks = {
        "email absent": EMAIL.encode() not in raw,
        "phone absent": b"415-555-0132" not in raw,
        "input still valid json": isinstance(
            json.loads(by_key["gen_ai.input.messages"].string_value), list
        ),
        "output still valid json": isinstance(
            json.loads(by_key["gen_ai.output.messages"].string_value), list
        ),
        "int kept": by_key["gen_ai.usage.input_tokens"].int_value == 105,
    }
    for name, ok in checks.items():
        print("PASS" if ok else "FAIL", name)
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
