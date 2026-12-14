import argparse
import hashlib
import json
import os
import sys
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from telemetry.modeler import CLOSE_AFTER_NS, HOUR_NS, to_ns
from telemetry.trace import utc

SQL_DIR = Path(__file__).resolve().parents[2] / "sql" / "daily"
KEYS = ["feature", "tenant", "prompt_version", "trace_model"]
SUMS = ["input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens", "cost_usd"]


class DailyError(Exception):
    pass


def day_start_ns(day: date) -> int:
    return to_ns(datetime(day.year, day.month, day.day, tzinfo=UTC))


def day_complete(w_ns: int, e_ns: int | None, day: date) -> bool:
    last_hour_closed = day_start_ns(day) + 25 * HOUR_NS + CLOSE_AFTER_NS
    return w_ns >= last_hour_closed or (e_ns is not None and e_ns >= w_ns)


def price_hash(prices: list[dict]) -> str:
    text = json.dumps(prices, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def parse_run(run: str) -> tuple[int, str]:
    n, _, p = run.partition("-")
    return int(n), p or _bad(run)


def _bad(run: str):
    raise ValueError(f"run must be <file_id>-<price_hash>, got {run!r}")


def rollup(table: pa.Table) -> dict[tuple, tuple]:
    unpriced = pc.cast(pc.is_null(table["cost_usd"]), pa.int64())
    grouped = (
        table.append_column("unpriced", unpriced)
        .group_by(KEYS)
        .aggregate(
            [("trace_id", "count_distinct"), ("span_id", "count")]
            + [(c, "sum") for c in SUMS]
            + [("unpriced", "sum")]
        )
    )
    return {
        tuple(r[k] for k in KEYS): (
            r["trace_id_count_distinct"],
            r["span_id_count"],
            *(r[f"{c}_sum"] for c in SUMS[:-1]),
            r["cost_usd_sum"] or Decimal(0),
            r["unpriced_sum"],
        )
        for r in grouped.to_pylist()
    }


def _sql(name: str) -> str:
    return (SQL_DIR / f"{name}.sql").read_text()


def _iso(dt: datetime | None) -> str | None:
    return None if dt is None else dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _price_doc(r: tuple) -> dict:
    keys = ["price_id", "provider", "model", "min_prompt_tokens"]
    rates = ["input_per_mtok", "output_per_mtok", "cache_read_per_mtok", "cache_write_per_mtok"]
    return (
        dict(zip(keys, r[:4], strict=True))
        | {"valid_from": _iso(r[4]), "valid_to": _iso(r[5])}
        | {k: None if v is None else str(v) for k, v in zip(rates, r[6:], strict=True)}
    )


def daily_inputs(conn, lake: Path, day: date, source: str) -> Path:
    w, e = conn.execute(_sql("watermark"), {"source": source}).fetchone()
    if w is None or not day_complete(w, e, day):
        raise DailyError(f"day {day} of {source} is not complete")
    lo = utc(day_start_ns(day) - HOUR_NS)
    hi = utc(day_start_ns(day) + 25 * HOUR_NS)
    files = conn.execute(_sql("files"), {"source": source, "lo": lo, "hi": hi}).fetchall()
    if not files:
        raise DailyError(f"no span files for {source} on {day}")
    prices = [_price_doc(r) for r in conn.execute(_sql("prices"))]
    n, p = max(f[0] for f in files), price_hash(prices)
    doc = {
        "day": str(day),
        "source": source,
        "max_file_id": n,
        "price_hash": p,
        "files": [{"file_id": f, "path": path, "rows": n_rows} for f, path, n_rows in files],
        "prices": prices,
    }
    out = lake / "_daily" / f"source={source}" / f"day={day}" / f"inputs-{n}-{p}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc))
    os.replace(tmp, out)
    return out


def load_daily(conn, lake: Path, day: date, source: str, run: str) -> tuple[int, int]:
    n, p = parse_run(run)
    gold = lake / "gold" / "llm_calls" / f"source={source}" / f"day={day}" / f"run-{run}"
    if not (gold / "_SUCCESS").exists():
        raise DailyError(f"{gold} has no _SUCCESS")
    rows = [
        (day, source, *key, *measures, n, p)
        for key, measures in rollup(pq.read_table(gold, partitioning=None)).items()
    ]
    params = {"day": day, "source": source}
    with conn.transaction():
        conn.execute("select pg_advisory_xact_lock(hashtext(%s))", (f"cost_daily {source} {day}",))
        (stored,) = conn.execute(_sql("stored_file_id"), params).fetchone()
        if stored is not None and n < stored:
            raise DailyError(f"run file id {n} is below the stored {stored}")
        if stored is not None and not rows:
            raise DailyError("rebuild produced no groups for a day that has stored rows")
        conn.execute("create temp table daily_fresh (like mart.cost_daily) on commit drop")
        with conn.cursor() as cur:
            cur.executemany(_sql("insert_fresh"), rows)
        upserted = conn.execute(_sql("upsert_daily"), params).rowcount
        deleted = conn.execute(_sql("delete_vanished_daily"), params).rowcount
    return upserted, deleted


def _args(prog: str, argv: list[str], run: bool = False):
    ap = argparse.ArgumentParser(prog=f"python -m telemetry {prog}")
    ap.add_argument("--day", required=True, type=date.fromisoformat)
    ap.add_argument("--source", required=True)
    if run:
        ap.add_argument("--run", required=True)
    return ap.parse_args(argv)


def inputs_main(argv: list[str]) -> int:
    args = _args("daily-inputs", argv)
    import psycopg

    lake = Path(os.environ["LTW_LAKE"])
    with psycopg.connect(os.environ["PG_DSN"], autocommit=True) as conn:
        try:
            print(daily_inputs(conn, lake, args.day, args.source))
        except DailyError as err:
            print(f"daily-inputs: {err}", file=sys.stderr)
            return 2
    return 0


def load_main(argv: list[str]) -> int:
    args = _args("load-daily", argv, run=True)
    import psycopg

    lake = Path(os.environ["LTW_LAKE"])
    with psycopg.connect(os.environ["PG_DSN"], autocommit=True) as conn:
        try:
            upserted, deleted = load_daily(conn, lake, args.day, args.source, args.run)
        except (DailyError, ValueError) as err:
            print(f"load-daily: {err}", file=sys.stderr)
            return 2
    print(f"load-daily day={args.day} source={args.source} upserted={upserted} deleted={deleted}")
    return 0
