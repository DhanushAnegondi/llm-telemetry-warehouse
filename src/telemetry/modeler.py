import argparse
import os
import sys
import time
from collections import defaultdict
from collections.abc import Iterator, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import sleep

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from telemetry.cost import Price
from telemetry.trace import COLUMNS, EPOCH, SpanRow, build, utc

CLOSE_AFTER_NS = 180 * 10**9
HOUR_NS = 3600 * 10**9
LOOP_S = 30
END_OF_RUN = "ltw.end_of_run"
SQL_DIR = Path(__file__).resolve().parents[2] / "sql" / "modeler"


@dataclass(frozen=True)
class PassStats:
    files: int
    written: int
    restated: int
    still_open: int
    late_spans: int
    span_conflicts: int
    calls_without_usage: int
    bad_usage_calls: int


def closed(last_end_ns: int, w_ns: int, e_ns: int | None) -> bool:
    return w_ns >= last_end_ns + CLOSE_AFTER_NS or (e_ns is not None and e_ns >= w_ns)


def run_pass(
    conn, lake: Path, reprice: tuple[datetime, datetime] | None = None, include_drill=False
) -> PassStats:
    started = time.monotonic()
    with conn.transaction():
        (top,) = conn.execute(
            "select coalesce(max(file_id), 0) from ops.landing_file where kind = 'spans'"
        ).fetchone()
        marks = dict(
            conn.execute("select job, value from ops.job_watermark where job like 'modeler.%'")
        )
        done = marks.get("modeler.file_id", 0)
        if reprice:
            top = done
        sources = {
            s: (w, e, to_ns(first))
            for s, w, e, first in conn.execute(_sql("sources"), {"top": top})
        }
        open_from = {s: marks.get(f"modeler.open_from.{s}", v[2]) for s, v in sources.items()}
        files = (
            []
            if reprice
            else conn.execute(
                _sql("candidate_files"),
                {
                    "top": top,
                    "done": done,
                    "sources": list(open_from),
                    "open_from": [utc(v) for v in open_from.values()],
                },
            ).fetchall()
        )

        extent: dict[bytes, tuple[int, int]] = {}
        for _, row in _rows(lake, files, ("trace_id", "name", "start_ns", "end_ns")):
            if row["name"] != END_OF_RUN:
                _widen(extent, row["trace_id"], row["start_ns"], row["end_ns"])
        if reprice:
            for tid, start, end in conn.execute(
                "select trace_id, start_at, end_at from mart.trace"
                " where start_at < %(to)s and end_at >= %(from)s",
                {"from": reprice[0], "to": reprice[1]},
            ):
                _widen(extent, bytes(tid), to_ns(start), to_ns(end))
        stored = {
            bytes(tid): (to_ns(hour), to_ns(start), to_ns(end))
            for tid, hour, start, end in conn.execute(
                "select trace_id, hour, start_at, end_at from mart.trace"
                " where trace_id = any(%(ids)s::bytea[])",
                {"ids": list(extent)},
            )
        }
        for tid, (_, start, end) in stored.items():
            _widen(extent, tid, start, end)

        hours = {
            h
            for lo, hi in extent.values()
            for h in range(_hour(lo) - HOUR_NS, _hour(hi) + 2 * HOUR_NS, HOUR_NS)
        }
        span_files = conn.execute(
            "select file_id, path from ops.landing_file"
            " where kind = 'spans' and file_id <= %(top)s"
            " and event_hour = any(%(hours)s::timestamptz[]) order by file_id",
            {"top": top, "hours": [utc(h) for h in sorted(hours)]},
        ).fetchall()
        spans: dict[bytes, list[SpanRow]] = defaultdict(list)
        late = 0
        for fid, row in _rows(lake, span_files, COLUMNS, keep=extent):
            if row["name"] != END_OF_RUN:
                spans[row["trace_id"]].append(SpanRow(file_id=fid, **row))
                late += fid > done and row["trace_id"] in stored

        prices = _prices(conn, include_drill)
        results = {tid: build(rows, prices) for tid, rows in spans.items()}
        ready, open_hours = [], defaultdict(list)
        for tid, r in results.items():
            w, e, _ = sources[r.row["source"]]
            if tid in stored or closed(r.last_end_ns, w, e):
                ready.append(r)
            else:
                open_hours[r.row["source"]].append(_hour(to_ns(r.row["start_at"])))

        revisions = _upsert_traces(conn, [r.row for r in ready])
        written = [r for r in ready if r.row["trace_id"] in revisions]
        touched = {stored[r.row["trace_id"]][0] for r in ready if r.row["trace_id"] in stored}
        touched |= {_hour(to_ns(r.row["start_at"])) for r in ready}
        if touched:
            params = {"hours": [utc(h) for h in sorted(touched)]}
            conn.execute(_sql("rebuild_hourly"), params)
            conn.execute(_sql("delete_vanished_hourly"), params)

        marks = {"modeler.file_id": top} | {
            f"modeler.open_from.{s}": min(open_hours[s], default=_hour(w))
            for s, (w, _, _) in sources.items()
        }
        stats = PassStats(
            files=len(span_files),
            written=len(revisions),
            restated=sum(1 for rev in revisions.values() if rev > 1),
            still_open=sum(len(v) for v in open_hours.values()),
            late_spans=late,
            span_conflicts=sum(r.span_conflicts for r in written),
            calls_without_usage=sum(r.calls_without_usage for r in written),
            bad_usage_calls=sum(r.bad_usage_calls for r in written),
        )
        with conn.cursor() as cur:
            if not reprice:
                cur.executemany(
                    "insert into ops.job_watermark (job, value) values (%s, %s)"
                    " on conflict (job) do update set value = excluded.value",
                    list(marks.items()),
                )
            metrics = {
                "modeler_pass_s": time.monotonic() - started,
                "late_spans": stats.late_spans,
                "restated_traces": stats.restated,
                "span_conflicts": stats.span_conflicts,
                "calls_without_usage": stats.calls_without_usage,
                "bad_usage_calls": stats.bad_usage_calls,
            }
            cur.executemany(
                "insert into ops.metric (at, name, labels, value) values (now(), %s, '{}', %s)",
                list(metrics.items()),
            )
    return stats


def to_ns(dt: datetime) -> int:
    return (dt - EPOCH) // timedelta(microseconds=1) * 1000


def _hour(ns: int) -> int:
    return ns - ns % HOUR_NS


def _widen(extent: dict, tid: bytes, start: int, end: int) -> None:
    lo, hi = extent.get(tid, (start, end))
    extent[tid] = (min(lo, start), max(hi, end))


def _rows(lake: Path, files, columns: Sequence[str], keep=None) -> Iterator[tuple[int, dict]]:
    for fid, path in files:
        table = pq.read_table(lake / path, columns=list(columns), partitioning=None)
        if keep is not None:
            ids = pa.array(list(keep), table.schema.field("trace_id").type)
            table = table.filter(pc.is_in(table["trace_id"], value_set=ids))
        for row in table.to_pylist():
            yield fid, row


def _prices(conn, include_drill: bool) -> list[Price]:
    return [
        Price(*r[:4], to_ns(r[4]), None if r[5] is None else to_ns(r[5]), *r[6:])
        for r in conn.execute(_sql("prices"), {"include_drill": include_drill})
    ]


def _upsert_traces(conn, rows: list[dict]) -> dict[bytes, int]:
    revisions: dict[bytes, int] = {}
    if not rows:
        return revisions
    with conn.cursor() as cur:
        cur.executemany(_sql("upsert_trace"), rows, returning=True)
        while True:
            revisions |= {bytes(tid): rev for tid, rev in cur.fetchall()}
            if not cur.nextset():
                return revisions


def _sql(name: str) -> str:
    return (SQL_DIR / f"{name}.sql").read_text()


def _utc_arg(text: str) -> datetime:
    dt = datetime.fromisoformat(text)
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="python -m telemetry modeler")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--reprice", action="store_true")
    ap.add_argument("--from", dest="start", type=_utc_arg)
    ap.add_argument("--to", dest="end", type=_utc_arg)
    args = ap.parse_args(argv)
    if args.reprice and not (args.start and args.end and args.start < args.end):
        ap.error("--reprice needs --from T1 --to T2 with T1 < T2")
    reprice = (args.start, args.end) if args.reprice else None
    include_drill = reprice is not None and os.environ.get("LTW_PRICE_DRILL") == "1"

    import psycopg

    lake = Path(os.environ["LTW_LAKE"])
    delay = 1
    while True:
        try:
            with psycopg.connect(os.environ["PG_DSN"], autocommit=True) as conn:
                lock = "select pg_try_advisory_lock(hashtext('modeler'))"
                if not conn.execute(lock).fetchone()[0]:
                    print("modeler: lock held by another runner", file=sys.stderr)
                    return 4
                while True:
                    stats = run_pass(conn, lake, reprice, include_drill)
                    print("modeler pass " + " ".join(f"{k}={v}" for k, v in asdict(stats).items()))
                    if args.once or reprice:
                        return 0
                    delay = 1
                    sleep(LOOP_S)
        except psycopg.OperationalError as e:
            print(f"modeler: transient {e}; retry in {delay} s", file=sys.stderr)
            sleep(delay)
            delay = min(delay * 2, 60)
