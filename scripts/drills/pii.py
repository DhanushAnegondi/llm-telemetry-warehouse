import time

import pyarrow.parquet as pq
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from scripts.drills.common import eq, over
from scripts.drills.pipeline import ID_SOURCE, TURN_IN, TURN_OUT, Usage, replay, scratch, turns
from scripts.drills.scratch_stream import scratch_collector, stream_name

import genai

NAME = "PII in prompts"
TURNS = 50
MASK = "redaction.masked.count"
SYNTHETIC = ("@example.test", "415-555-")


def synthetic(i: int) -> str:
    return f"contact user{i}@example.test or call 415-555-{i:04d} about order {i}"


def checks(sent, masked_spans, payload_rows, payload_hits, lander_hits):
    return [
        eq("turns_sent", TURNS, sent),
        eq("spans_with_collector_mask_count", TURNS, masked_spans),
        over("payload_rows_scanned", 0, payload_rows),
        eq("pii_leak_hits_on_payloads", 0, payload_hits),
        eq("lander_pii_hits", 0, lander_hits),
    ]


def stable_tail(s, polls=10):
    last, still = -1, 0
    for _ in range(polls * 3):
        tail = s.stream.tail_offset(s.stream_name)
        still = still + 1 if tail == last and tail > 0 else 0
        if still >= 2:
            return tail
        last = tail
        time.sleep(1)
    raise RuntimeError("stream did not settle")


def files(root, kind):
    return sorted((root / kind).rglob("*.parquet")) if (root / kind).exists() else []


def run(args):
    stream = stream_name("pii")
    with scratch("pii", stream) as s, scratch_collector(stream) as endpoint:
        exporter = OTLPSpanExporter(endpoint=endpoint + "/v1/traces")
        producer = genai.setup("traffic", exporter, id_source=ID_SOURCE, replay_run="r-drill-pii")
        stats = replay(
            turns(TURNS, synthetic), 1e9, producer, lambda _h, _r: Usage(TURN_IN, TURN_OUT)
        )
        genai.shutdown(producer)
        stable_tail(s)
        s.land()
        masked = sum(
            MASK in (a or "")
            for f in files(s.lake, "spans")
            for a in pq.read_table(f, columns=["attrs_json"]).column("attrs_json").to_pylist()
        )
        texts = [
            t
            for f in files(s.payloads, "payloads")
            for t in pq.read_table(f, columns=["content_json"]).column("content_json").to_pylist()
        ]
        hits = sum(any(m in t for m in SYNTHETIC) for t in texts)
        lander_hits = s.rows(
            "select coalesce(sum(value), 0) from ops.metric where name = 'lander_pii_hits'"
        )[0][0]
    print(f"payload rows scanned: {len(texts)}; spans_dropped {stats.spans_dropped}")
    return checks(stats.sent, masked, len(texts), hits, int(lander_hits))
