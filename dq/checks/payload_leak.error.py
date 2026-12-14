import os
from pathlib import Path

import pyarrow.parquet as pq

from dqkit import Skip
from telemetry.pii import patterns

CONFIG = Path(__file__).parents[2] / "collector/config.yaml"
EVAL_COLUMNS = ["messages_json", "reference_output_json"]


def hits(texts, pats):
    for row, text in enumerate(texts):
        if text is None:
            continue
        for k, pattern in enumerate(pats):
            if pattern.search(text):
                yield row, k


def check(conn):
    payloads, evals = os.environ.get("LTW_PAYLOADS"), os.environ.get("LTW_EVALS")
    if not payloads and not evals:
        raise Skip("LTW_PAYLOADS and LTW_EVALS are not set")
    pats = patterns(CONFIG)
    out = []
    for file in sorted(Path(payloads).rglob("*.parquet")) if payloads else []:
        texts = pq.read_table(file, columns=["content_json"]).column("content_json").to_pylist()
        out += [
            {
                "rule_id": "payload_leak",
                "file": str(file.relative_to(payloads)),
                "row": r,
                "pattern": k,
            }
            for r, k in hits(texts, pats)
        ]
    versions = []
    if evals:
        versions = conn.execute(
            "select dataset, version, path from eval.dataset_version"
            " where deleted_at is null order by dataset, version"
        ).fetchall()
    for dataset, version, path in versions:
        if not (Path(evals) / path).is_file():
            continue
        table = pq.read_table(Path(evals) / path, columns=["item_id", *EVAL_COLUMNS])
        ids = table.column("item_id").to_pylist()
        for column in EVAL_COLUMNS:
            out += [
                {
                    "rule_id": "eval_leak",
                    "dataset": dataset,
                    "version": version,
                    "item_id": ids[r],
                    "column": column,
                    "pattern": k,
                }
                for r, k in hits(table.column(column).to_pylist(), pats)
            ]
    return out
