import os
from collections import Counter
from decimal import Decimal
from pathlib import Path

import pyarrow.parquet as pq

from dqkit import Skip

MEASURES = ["cost_usd", "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens"]
MART_TRACES = (
    "select trace_id, last_file_id, n_calls, cost_usd, input_tokens, output_tokens,"
    " cache_read_tokens, cache_write_tokens, unpriced_calls from mart.trace"
    " where source = %(source)s and start_at >= (cast(%(day)s as timestamp) at time zone 'UTC')"
    " and start_at < (cast(%(day)s as timestamp) at time zone 'UTC') + interval '1 day'"
)


def check(conn):
    root = os.environ.get("LTW_LAKE")
    if not root:
        raise Skip("LTW_LAKE is not set")
    runs = conn.execute(
        "select distinct on (day, source) day, source, max_file_id, price_hash"
        " from mart.cost_daily order by day, source, max_file_id desc"
    ).fetchall()
    out = []
    for day, source, last_file, price_hash in runs:
        folder = (
            Path(root) / f"gold/llm_calls/source={source}/day={day}/run-{last_file}-{price_hash}"
        )
        files = sorted(folder.glob("*.parquet"))
        if not files:
            out.append(
                {
                    "rule_id": "gold_run_missing",
                    "day": str(day),
                    "source": source,
                    "path": str(folder.relative_to(root)),
                }
            )
            continue
        out += compare(conn, str(day), source, last_file, files)
    return out


def gold_sums(files, day, source):
    sums, unpriced, seen, bad, out = {}, Counter(), set(), set(), []
    for row in pq.read_table(
        files, columns=["trace_id", "span_id", *MEASURES], partitioning=None
    ).to_pylist():
        trace, span = row["trace_id"], row["span_id"]
        if (trace, span) in seen:
            out.append(
                {
                    "rule_id": "duplicate_span",
                    "day": day,
                    "source": source,
                    "trace_id": trace.hex(),
                    "span_id": span.hex(),
                }
            )
            continue
        seen.add((trace, span))
        tokens = [row[m] for m in MEASURES[1:]]
        if None in tokens:
            bad.add(trace)
            continue
        total = sums.setdefault(trace, [Decimal(0), 0, 0, 0, 0])
        if row["cost_usd"] is None:
            unpriced[trace] += 1
        else:
            total[0] += row["cost_usd"]
        for k, value in enumerate(tokens, 1):
            total[k] += value
    return sums, unpriced, bad, out


def compare(conn, day, source, last_file, files):
    sums, unpriced_gold, bad, out = gold_sums(files, day, source)
    rows = conn.execute(MART_TRACES, {"source": source, "day": day}).fetchall()
    mart_ids = {bytes(r[0]) for r in rows}
    for trace_id, last, n_calls, cost, *tokens, unpriced in rows:
        trace_id = bytes(trace_id)
        if last > last_file or n_calls == 0 or trace_id in bad:
            continue
        gold = sums.get(trace_id, [Decimal(0), 0, 0, 0, 0])
        key = {"day": day, "source": source, "trace_id": trace_id.hex()}
        if cost != gold[0]:
            out.append({"rule_id": "cost_differs", **key, "mart": str(cost), "gold": str(gold[0])})
        if unpriced_gold[trace_id] > unpriced:
            out.append(
                {
                    "rule_id": "unpriced_differs",
                    **key,
                    "mart": unpriced,
                    "gold": unpriced_gold[trace_id],
                }
            )
        if unpriced == 0 and tokens != gold[1:]:
            out.append(
                {"rule_id": "tokens_differ", **key, "mart": str(tokens), "gold": str(gold[1:])}
            )
    out += [
        {"rule_id": "gold_null_value", "day": day, "source": source, "trace_id": t.hex()}
        for t in sorted(bad)
    ]
    out += [
        {"rule_id": "gold_trace_missing_in_mart", "day": day, "source": source, "trace_id": t.hex()}
        for t in sorted(set(sums) - mart_ids)
    ]
    return out
