import os
from pathlib import Path

import pyarrow.parquet as pq

from dqkit import Skip

COLUMNS = [
    "trace_id",
    "span_id",
    "input_tokens",
    "output_tokens",
    "cache_read_tokens",
    "cache_write_tokens",
]
BY_DAY = (
    "select path from ops.landing_file where kind = 'spans'"
    " and event_hour >= (cast(%(day)s as timestamp) at time zone 'UTC')"
    " and event_hour < (cast(%(day)s as timestamp) at time zone 'UTC') + interval '1 day'"
    " order by file_id"
)
SINCE_LAST_RUN = (
    "select path from ops.landing_file where kind = 'spans' and landed_at > coalesce("
    "(select max(ran_at) from ops.dq_result where check_id = 'bad_usage'"
    " and status in ('pass', 'fail')), cast('-infinity' as timestamptz)) order by file_id"
)


def check(conn, day=None):
    root = os.environ.get("LTW_LAKE")
    if not root:
        raise Skip("LTW_LAKE is not set")
    files = conn.execute(SINCE_LAST_RUN if day is None else BY_DAY, {"day": day}).fetchall()
    out = []
    for (path,) in files:
        if not (Path(root) / path).is_file():
            out.append({"rule_id": "landing_file_missing", "file": path})
            continue
        for row in pq.read_table(Path(root) / path, columns=COLUMNS).to_pylist():
            counts = [row[c] or 0 for c in COLUMNS[2:]]
            if min(counts) < 0:
                rule = "negative_token_count"
            elif counts[2] + counts[3] > counts[0]:
                rule = "cache_exceeds_input"
            else:
                continue
            out.append(
                {
                    "rule_id": rule,
                    "file": path,
                    "trace_id": row["trace_id"].hex(),
                    "span_id": row["span_id"].hex(),
                    "tokens": counts,
                }
            )
    return out
