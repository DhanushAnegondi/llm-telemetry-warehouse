"""Evals (M1.10): sample, redact, dedup, freeze, judge, calibrate, gate (design section 10)."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Item:
    """One eval example; the items.parquet row of docs/interfaces.md section 13."""

    item_id: str
    trace_id: bytes
    stratum: str
    feature: str
    model: str
    language: str
    turn_index: int
    messages_json: str
    reference_output_json: str
    minhash_cluster: int = 0
