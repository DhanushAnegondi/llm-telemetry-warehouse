import re
import statistics
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from hashlib import sha256

import pika
import pyarrow.parquet as pq
from common import RMQ_URL, make_span, post, read_stream, request
from opentelemetry.proto.trace.v1.trace_pb2 import Span

SHARD = "data/raw/wildchat/train-00011-of-00014.parquet"
DAY = datetime(2024, 2, 17, tzinfo=UTC)
WINDOWS = (256, 128, 64, 32)


def broker_limit():
    out = subprocess.run(
        [
            "docker",
            "exec",
            "ltw-rabbitmq",
            "rabbitmqctl",
            "eval",
            "application:get_env(rabbit, max_message_size).",
        ],
        capture_output=True,
        text=True,
        check=False,
    ).stdout
    return int(re.search(r"\d+", out).group())


def text_messages(msgs):
    return [{"role": m["role"], "parts": [{"type": "text", "content": m["content"]}]} for m in msgs]


def day_spans():
    spans = []
    lo, hi = DAY, DAY + timedelta(days=1)
    pf = pq.ParquetFile(SHARD)
    for g in range(pf.metadata.num_row_groups):
        cols = ["conversation_hash", "model", "timestamp", "conversation"]
        for row in pf.read_row_group(g, columns=cols).to_pylist():
            if row["timestamp"] < lo:
                continue
            msgs = row["conversation"]
            for i, m in enumerate(msgs):
                if m["role"] != "assistant" or not lo <= m["timestamp"] < hi:
                    continue
                tid = sha256(f"wildchat-1m:{m['turn_identifier']}".encode()).digest()[:16]
                root_id = sha256(tid + b"chat_turn").digest()[:8]
                leaf_id = sha256(tid + b"chat").digest()[:8]
                ts = int(m["timestamp"].timestamp() * 1e9)
                app = {"app.tenant": m["country"] or "unknown", "app.language": m["language"]}
                root = make_span(tid, root_id, "chat_turn", app, ts, kind=Span.SPAN_KIND_SERVER)
                leaf_attrs = {
                    "gen_ai.operation.name": "chat",
                    "gen_ai.request.model": row["model"],
                    "gen_ai.conversation.id": row["conversation_hash"],
                    "gen_ai.input.messages": text_messages(msgs[:i]),
                    "gen_ai.output.messages": text_messages([m]),
                    **app,
                }
                leaf = make_span(tid, leaf_id, f"chat {row['model']}", leaf_attrs, ts, root_id)
                spans.append((ts, root.SerializeToString(), leaf.SerializeToString()))
    spans.sort(key=lambda t: t[0])
    return spans


def best_window(sizes, w):
    run = sum(sizes[:w])
    best, at = run, 0
    for i in range(w, len(sizes)):
        run += sizes[i] - sizes[i - w]
        if run > best:
            best, at = run, i - w + 1
    return best, at


def oversize_probe(limit):
    conn = pika.BlockingConnection(pika.URLParameters(RMQ_URL))
    ch = conn.channel()
    ch.queue_declare("ltw_spike_s3", durable=True, arguments={"x-queue-type": "stream"})
    ch.confirm_delivery()
    for size in (limit - 4096, limit + 1):
        try:
            ch.basic_publish("", "ltw_spike_s3", b"x" * size)
            print(f"publish {size} bytes: accepted")
        except pika.exceptions.AMQPError as e:
            print(f"publish {size} bytes: refused {type(e).__name__} {e}")
            break
    cleanup = pika.BlockingConnection(pika.URLParameters(RMQ_URL))
    cleanup.channel().queue_delete("ltw_spike_s3")
    cleanup.close()


def main() -> int:
    limit = broker_limit()
    print(f"broker max_message_size {limit} bytes ({limit / 2**20:.1f} MiB), half {limit // 2}")
    spans = day_spans()
    flat = [b for _, root, leaf in spans for b in (root, leaf)]
    sizes = [len(b) for b in flat]
    leaves = sorted((len(leaf) for _, _, leaf in spans), reverse=True)
    print(f"day {DAY.date()}: turns {len(spans)} spans {len(flat)} total {sum(sizes)} bytes")
    p50, p99 = statistics.median(leaves), leaves[len(leaves) // 100]
    print(f"leaf bytes p50 {p50:.0f} p99 {p99} max {leaves[0]}")
    verdict = {}
    for w in WINDOWS:
        best, at = best_window(sizes, w)
        top = sum(leaves[: w // 2]) + sum(len(r) for _, r, _ in spans[: w // 2])
        verdict[w] = max(best, top)
        print(f"window {w:3d} spans: largest consecutive {best}, largest any-{w // 2}-turns {top}")
    best, at = best_window(sizes, 256)
    batch = request([Span.FromString(b) for b in flat[at : at + 256]])
    wire = len(batch.SerializeToString())
    print(f"largest real 256-span batch serialized: {wire} bytes = {wire / limit:.1%} of limit")
    since = datetime.now(UTC) - timedelta(seconds=2)
    started = time.monotonic()
    status = post(batch, timeout=60)
    print(f"post through Collector: http {status} in {time.monotonic() - started:.2f}s")
    first = batch.resource_spans[0].scope_spans[0].spans[0].trace_id
    landed = [len(b) for _, b in read_stream(since=since, idle=5) if first in b]
    print("landed message bytes on otlp_spans:", landed)
    oversize_probe(limit)
    ok = bool(landed) and wire < limit / 2
    print("PASS" if ok else "FAIL", "largest real batch < limit / 2")
    for w, v in verdict.items():
        print(f"batch of {w} spans worst case {v} bytes fits half limit: {v < limit / 2}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
