import hashlib
import json
import os
import time
from pathlib import Path

import pytest
from tests.unit.telemetry.spans import H05, S, request, span

from telemetry import lander, landing, otlp, pii

pytestmark = [
    pytest.mark.perf,
    pytest.mark.skipif(os.environ.get("RUN_PERF") != "1", reason="RUN_PERF=1 only"),
]
SPANS, PER_MESSAGE = 10_000, 128
TEXT = "Give my modelled chemical formula for phenyl tetra-thio-tetrahedranide, please. " * 2


def content(role):
    return json.dumps([{"role": role, "parts": [{"type": "text", "content": TEXT}]}])


def synthetic(i):
    trace = hashlib.sha256(b"perf" + i.to_bytes(4, "big")).digest()[:16]
    return span(
        trace,
        hashlib.sha256(trace).digest()[:8],
        "chat gpt-3.5-turbo-0125",
        H05 + i * S,
        H05 + i * S + S,
        {
            "gen_ai.operation.name": "chat",
            "gen_ai.request.model": "gpt-3.5-turbo-0125",
            "gen_ai.usage.input_tokens": 105,
            "gen_ai.usage.output_tokens": 46,
            "app.feature": "wildchat-gpt35",
            "app.tenant": "Russia",
            "app.turn_index": 2,
            "app.language": "English",
            "gen_ai.input.messages": content("user"),
            "gen_ai.output.messages": content("assistant"),
        },
    )


def test_decode_and_write_10000_spans(tmp_path):
    rows = [synthetic(i) for i in range(SPANS)]
    bodies = [request(("traffic", rows[i : i + PER_MESSAGE])) for i in range(0, SPANS, PER_MESSAGE)]
    pats = pii.patterns(Path("collector/config.yaml"))
    roots = landing.Roots(tmp_path / "lake", tmp_path / "payloads")
    started = time.perf_counter()
    decoded = [otlp.decode(b, o, pats) for o, b in enumerate(bodies)]
    flush = lander.land(decoded, 0, len(bodies) - 1, roots, time.time_ns())
    seconds = time.perf_counter() - started
    assert flush.counts.spans_landed == SPANS
    print(
        f"\nmeasured: {SPANS} spans in {len(bodies)} messages, {sum(map(len, bodies))} bytes,"
        f" {flush.metrics['payloads_kept']} payload rows, {len(flush.files)} files:"
        f" {seconds:.3f} s, {SPANS / seconds:,.0f} spans/s"
    )
