"""Stratified sampler over closed English traces with a kept payload (design section 10)."""

import random
import re
from collections import defaultdict
from dataclasses import replace
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from evals import Item
from telemetry.pii import scan

LONG_OUTPUT = 1018  # measured p95 of output tokens per call
IN, OUT = "gen_ai.input.messages", "gen_ai.output.messages"

CANDIDATES = """
select trace_id, start_at, feature, model, turn_index, language,
       max_call_output_tokens, redacted, n_errors
from mart.trace
where payload_kept and language = 'English' and start_at >= %s and start_at < %s
order by start_at, trace_id
"""
LANDED = "select file_id, path from ops.landing_file where kind = 'payloads' order by file_id"
PAYLOAD_COLS = ["stream_offset", "trace_id", "span_id", "attr", "content_json"]


def turn_bucket(turn: int | None) -> str:
    t = turn or 1
    return "turn1" if t <= 1 else "turn2-3" if t <= 3 else "turn4-7" if t <= 7 else "turn8+"


def stratum(row: dict) -> str:
    return "|".join(
        [
            row["feature"],
            row["model"],
            turn_bucket(row["turn_index"]),
            "long" if row["max_call_output_tokens"] >= LONG_OUTPUT else "short",
            "redacted" if row["redacted"] else "plain",
            "error" if row["n_errors"] else "ok",
        ]
    )


def allocate(sizes: dict[str, int], n: int, floor: int = 10) -> dict[str, int]:
    """Largest-remainder proportional shares of n, each raised to the floor, capped by size."""
    total = sum(sizes.values())
    take = {k: n * s // total for k, s in sizes.items()}
    spare = n - sum(take.values())
    for k in sorted(sizes, key=lambda k: (-(n * sizes[k] % total), k))[:spare]:
        take[k] += 1
    return {k: min(sizes[k], max(take[k], floor)) for k in sizes}


def redact(items: list[Item], pats: list[re.Pattern[str]]) -> tuple[list[Item], int]:
    out, hits = [], 0
    for i in items:
        msgs, a = scan(i.messages_json, pats)
        ref, b = scan(i.reference_output_json, pats)
        out.append(replace(i, messages_json=msgs, reference_output_json=ref))
        hits += a + b
    return out, hits


def sample(conn, payloads: Path, n: int, seed: str, window: tuple[str, str]) -> list[Item]:
    """Items ordered by (start_at, trace_id), so dedup keeps the earliest of a cluster.

    A trace contributes the input of its first model call and the output of its last one.
    """
    cur = conn.cursor()
    cur.execute(CANDIDATES, window)
    cols = [d.name for d in cur.description]
    rows = [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]
    if not rows:
        return []
    strata: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        strata[stratum(r)].append(r)
    take = allocate({s: len(rs) for s, rs in strata.items()}, n)
    chosen = [
        r for s, rs in strata.items() for r in random.Random(f"{seed}:{s}").sample(rs, take[s])
    ]
    chosen.sort(key=lambda r: (r["start_at"], bytes(r["trace_id"])))
    ids = pa.array([bytes(r["trace_id"]) for r in chosen], pa.binary(16))
    wanted = pc.field("trace_id").isin(ids) & pc.field("attr").isin([IN, OUT])
    found = []  # only landed files: a .tmp or unlisted file in the directory is never read
    for file_id, path in conn.execute(LANDED).fetchall():
        table = pq.read_table(Path(payloads) / path, columns=PAYLOAD_COLS, filters=wanted)
        found += [p | {"file_id": file_id} for p in table.to_pylist()]
    # shortcut: no span start in payload rows; (offset, file, span_id) is already a total order
    found.sort(key=lambda p: (p["stream_offset"], p["file_id"], p["span_id"]))
    first_in: dict[bytes, tuple[int, str]] = {}
    last_out: dict[bytes, tuple[int, str]] = {}
    for p in found:
        if p["attr"] == IN:
            first_in.setdefault(p["trace_id"], (p["stream_offset"], p["content_json"]))
        else:
            last_out[p["trace_id"]] = (p["stream_offset"], p["content_json"])
    items = []
    for r in chosen:
        tid = bytes(r["trace_id"])
        if tid in first_in and tid in last_out:
            items.append(
                Item(
                    item_id=tid.hex(),
                    trace_id=tid,
                    stratum=stratum(r),
                    feature=r["feature"],
                    model=r["model"],
                    language=r["language"],
                    turn_index=r["turn_index"] or 1,
                    messages_json=first_in[tid][1],
                    reference_output_json=last_out[tid][1],
                )
            )
    return items
