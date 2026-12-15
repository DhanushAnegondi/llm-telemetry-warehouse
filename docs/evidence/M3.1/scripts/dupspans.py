import os
import sys

import psycopg
import pyarrow.parquet as pq

lake = sys.argv[1]
with psycopg.connect(os.environ["PG_DSN"]) as c:
    paths = [p for (p,) in c.execute("select path from ops.landing_file where kind = 'spans'")]
rows, keys = 0, set()
for p in paths:
    t = pq.read_table(f"{lake}/{p}", columns=["trace_id", "span_id"])
    rows += t.num_rows
    keys.update(zip(t["trace_id"].to_pylist(), t["span_id"].to_pylist()))
print(f"manifested span files={len(paths)} rows={rows} distinct (trace_id, span_id)={len(keys)} duplicates={rows - len(keys)}")
