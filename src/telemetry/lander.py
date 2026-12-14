import argparse
import json
import os
import re
import sys
import time
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

import psycopg
from google.protobuf.message import DecodeError

from obskit import sink
from telemetry import landing, ledger, otlp
from telemetry.pii import patterns
from telemetry.rmq import BrokerUnavailable, Delivery, Stream

CONSUMER = "lander"
STREAM = "otlp_spans"
FLUSH_S, FLUSH_SPANS, FLUSH_BYTES = 30, 20_000, 64 * 2**20
PREFETCH = 100
IDLE_S = 0.05
CONFIG_ERROR, UNDECODABLE, FENCED = 1, 2, 4
COLLECTOR_CONFIG = Path("collector/config.yaml")
PAYLOAD_TTL = timedelta(days=21)
EXPIRE_EVERY_S = 3600
SKIPPED = ledger.CommitCounts(1, 0, 1, 0, 0, 0, 0)


@dataclass(frozen=True, slots=True)
class LanderContext:
    roots: landing.Roots
    pats: list[re.Pattern[str]]
    flush_s: float = FLUSH_S
    flush_spans: int = FLUSH_SPANS


@dataclass(frozen=True, slots=True)
class Flush:
    first: int
    last: int
    files: list[landing.LandedFile]
    counts: ledger.CommitCounts
    metrics: dict[str, int]


def land(
    decoded: Sequence[otlp.Decoded], first: int, last: int, roots: landing.Roots, landed_at_ns: int
) -> Flush:
    kept_at: dict[tuple[bytes, bytes], int] = {}
    spans, dup = [], 0
    counts: Counter[str] = Counter()
    for d in decoded:
        counts.update(d.counts)
        for s in d.spans:
            if (s.trace_id, s.span_id) in kept_at:
                dup += 1
                continue
            kept_at[(s.trace_id, s.span_id)] = s.stream_offset
            spans.append(s)
    seen, payloads = set(), []
    for d in decoded:
        for p in d.payloads:
            key = (p.trace_id, p.span_id, p.attr)
            if kept_at[(p.trace_id, p.span_id)] == p.stream_offset and key not in seen:
                seen.add(key)
                payloads.append(p)
    files = landing.write_files(spans, payloads, roots, first, last, landed_at_ns)
    n = len(decoded)
    commit_counts = ledger.CommitCounts(
        n, n, 0, counts["spans_decoded"], len(spans), dup, counts["spans_invalid"]
    )
    metrics = {
        "payloads_kept": len(payloads),
        "lander_pii_hits": sum(p.pii_hits for p in payloads),
        "attr_type_errors": counts["attr_type_errors"],
        "content_not_json": counts["content_not_json"],
        "content_mask_repaired": counts["content_mask_repaired"],
        "source_other": counts["source_other"],
    }
    return Flush(first, last, files, commit_counts, metrics)


def commit(conn: psycopg.Connection, flush: Flush) -> bool:
    with conn.transaction():
        if not ledger.insert_commit(
            conn, CONSUMER, STREAM, flush.first, flush.last, counts=flush.counts
        ):
            return False
        conn.cursor().executemany(
            "insert into ops.landing_file (kind, source, stream, first_offset, last_offset,"
            " event_hour, path, rows, bytes, wm_end_ns, eor_ns)"
            " values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            [
                (f.kind, f.source, STREAM, f.first, f.last, f.event_hour, f.path, f.rows)
                + (f.bytes, f.wm_end_ns, f.eor_ns)
                for f in flush.files
            ],
        )
        labels = json.dumps({"consumer": CONSUMER, "stream": STREAM})
        conn.cursor().executemany(
            "insert into ops.metric (at, name, labels, value) values (now(), %s, %s, %s)",
            [(name, labels, value) for name, value in flush.metrics.items()],
        )
    return True


def expire_payloads(conn: psycopg.Connection, roots: landing.Roots, older_than: timedelta) -> int:
    with conn.transaction():
        paths = conn.execute(
            "delete from ops.landing_file where kind = 'payloads' and landed_at < now() - %s"
            " returning path",
            (older_than,),
        ).fetchall()
    for (path,) in paths:
        (roots.payloads / path).unlink(missing_ok=True)
    return len(paths)


def dead_letter(conn: psycopg.Connection, offset: int, error: Exception) -> bool:
    message = f"undecodable message at offset {offset} ({type(error).__name__}) skipped"
    with conn.transaction():
        if not ledger.insert_commit(conn, CONSUMER, STREAM, offset, offset, counts=SKIPPED):
            return False
        page = sink.Alert("undecodable", STREAM, "page", CONSUMER, message, f"undecodable:{offset}")
        sink.alert(conn, page)
    print(f"lander: page: {message}", file=sys.stderr)
    return True


def run_lander(ctx: LanderContext, stream, conn, stop_after: int | None = None) -> int:
    first = ledger.next_offset(conn, CONSUMER, STREAM)
    if stop_after is not None and first > stop_after:
        return 0
    pending: list[tuple[Delivery, otlp.Decoded]] = []
    n_spans = n_bytes = 0
    started, expired_at = time.monotonic(), float("-inf")

    def flush() -> bool:
        decoded = [d for _, d in pending]
        done = land(decoded, pending[0][0].offset, pending[-1][0].offset, ctx.roots, time.time_ns())
        if not commit(conn, done):
            return False
        stream.ack(pending[-1][0].tag)
        return True

    feed = stream.consume(STREAM, first, PREFETCH, IDLE_S)
    try:
        for d in feed:
            if time.monotonic() - expired_at >= EXPIRE_EVERY_S:
                expire_payloads(conn, ctx.roots, PAYLOAD_TTL)
                expired_at = time.monotonic()
            if d is not None:
                try:
                    decoded = otlp.decode(d.body, d.offset, ctx.pats)
                except (DecodeError, ValueError) as e:
                    if pending and not flush():
                        return FENCED
                    pending, n_spans, n_bytes = [], 0, 0
                    if not dead_letter(conn, d.offset, e):
                        return FENCED
                    stream.ack(d.tag)
                    if stop_after is not None and d.offset >= stop_after:
                        return 0
                    continue
                if not pending:
                    started = time.monotonic()
                pending.append((d, decoded))
                n_spans += len(decoded.spans)
                n_bytes += len(d.body)
            if not pending:
                continue
            reached = stop_after is not None and pending[-1][0].offset >= stop_after
            if not (
                reached
                or n_spans >= ctx.flush_spans
                or len(pending) >= PREFETCH
                or n_bytes >= FLUSH_BYTES
                or time.monotonic() - started >= ctx.flush_s
            ):
                continue
            if not flush():
                return FENCED
            pending, n_spans, n_bytes = [], 0, 0
            if reached:
                return 0
    finally:
        feed.close()
    return 0


def skip_offset(conn: psycopg.Connection, n: int) -> int:
    expected = ledger.next_offset(conn, CONSUMER, STREAM)
    if n != expected:
        print(f"lander: --skip-offset {n} refused: next offset is {expected}", file=sys.stderr)
        return UNDECODABLE
    with conn.transaction():
        ok = ledger.insert_commit(conn, CONSUMER, STREAM, n, n, counts=SKIPPED)
    return 0 if ok else FENCED


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m telemetry lander")
    parser.add_argument("--skip-offset", type=int)
    args = parser.parse_args(argv)
    try:
        dsn, url = os.environ["PG_DSN"], os.environ["LTW_AMQP_URL"]
        roots = landing.Roots(Path(os.environ["LTW_LAKE"]), Path(os.environ["LTW_PAYLOADS"]))
        ctx = LanderContext(roots, patterns(COLLECTOR_CONFIG))
    except (KeyError, ValueError, OSError) as e:
        print(f"lander: config: {type(e).__name__}: {e}", file=sys.stderr)
        return CONFIG_ERROR
    lock_conn, delay = None, 1
    try:
        while True:
            try:
                lock_conn = ledger.lock(dsn, CONSUMER, STREAM, lock_conn)
                if lock_conn is None:
                    print(f"lander: another {CONSUMER} holds the lock on {STREAM}", file=sys.stderr)
                    return FENCED
                with psycopg.connect(dsn, autocommit=True) as conn:
                    if args.skip_offset is not None:
                        return skip_offset(conn, args.skip_offset)
                    stream = Stream(url)
                    try:
                        return run_lander(ctx, stream, conn)
                    finally:
                        stream.close()
            except (BrokerUnavailable, psycopg.OperationalError) as e:
                print(f"lander: transient {type(e).__name__}: {e}; retry in {delay} s")
                time.sleep(delay)
                delay = min(delay * 2, 60)
    finally:
        if lock_conn is not None:
            lock_conn.close()
