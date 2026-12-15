import json
import sys
from collections import Counter
from pathlib import Path

import pyarrow.compute as pc
import pyarrow.parquet as pq

lake, payloads = Path(sys.argv[1]), Path(sys.argv[2])
spans, surr, surr_spans, keys = Counter(), Counter(), Counter(), Counter()
for f in sorted(lake.glob("spans/**/*.parquet")):
    t = pq.read_table(f, columns=["source", "attrs_json"])
    for src, a in zip(t["source"].to_pylist(), t["attrs_json"].to_pylist()):
        spans[src] += 1
        n = json.loads(a).get("app.content.surrogates_replaced")
        if n:
            surr[src] += int(n)
            surr_spans[src] += 1
pii, prows = Counter(), Counter()
for f in sorted(payloads.glob("**/*.parquet")):
    t = pq.read_table(f, columns=["source", "pii_hits"])
    for src in set(t["source"].to_pylist()):
        m = pc.equal(t["source"], src)
        pii[src] += pc.sum(pc.filter(t["pii_hits"], m)).as_py() or 0
        prows[src] += pc.sum(m).as_py()
for src in sorted(spans | prows):
    print(f"source={src} span_rows={spans[src]} surrogates_replaced_sum={surr[src]} "
          f"spans_with_surrogates={surr_spans[src]} payload_rows={prows[src]} pii_hits_sum={pii[src]}")
