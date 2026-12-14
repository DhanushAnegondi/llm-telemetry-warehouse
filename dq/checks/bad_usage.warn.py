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


def check(conn):
    root = os.environ.get("LTW_LAKE")
    if not root:
        raise Skip("LTW_LAKE is not set")
    files = conn.execute(
        "select path from ops.landing_file where kind = 'spans' order by file_id"
    ).fetchall()
    out = []
    for (path,) in files:
        if not (Path(root) / path).is_file():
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
