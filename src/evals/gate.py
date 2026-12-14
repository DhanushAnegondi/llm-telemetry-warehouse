"""Regression gate (D-010): paired bootstrap per gated item, one judge fingerprint only."""

from dataclasses import dataclass

from evals.judge import ITEMS, FingerprintMismatch
from evals.stats import bootstrap_ci

MIN_KAPPA = 0.7
MAX_DROP = -0.03
RULE = "fail if a gated item has ci_high < 0 and delta <= -0.03, or no item is gated"


@dataclass(frozen=True)
class Run:
    run_id: str
    dataset: str
    version: int
    judge_fingerprint: str
    status: str
    judgments: dict[str, dict[str, bool]]  # item_id -> rubric item -> pass


def _mean(xs) -> float:
    return sum(xs) / len(xs)


def gate(
    base: Run,
    cand: Run,
    fingerprint: str,
    kappas: dict[str, float],
    seed: int = 0,
    n_resamples: int = 2000,
) -> dict:
    """`kappas` are the calibration of `fingerprint`; both runs must be judged by it."""
    for r in (base, cand):
        if r.judge_fingerprint != fingerprint:
            raise FingerprintMismatch(f"run {r.run_id} judged by {r.judge_fingerprint}")
        if r.status != "done":
            raise ValueError(f"run {r.run_id} is {r.status}, not done")
    if (base.dataset, base.version) != (cand.dataset, cand.version):
        raise ValueError("runs are on different dataset versions")
    ids = sorted(base.judgments)
    if set(ids) != set(cand.judgments):
        raise ValueError("runs judged different items")
    items = {}
    for k, kap in kappas.items():
        b = [base.judgments[i][k] for i in ids]
        c = [cand.judgments[i][k] for i in ids]
        lo, hi = bootstrap_ci(lambda x, y: _mean(y) - _mean(x), [b, c], n_resamples, seed)
        gated = kap >= MIN_KAPPA
        items[k] = {"kappa": kap, "gated": gated, "delta": _mean(c) - _mean(b), "ci": [lo, hi]}
    gated = [v for v in items.values() if v["gated"]]
    fail = not gated or any(v["ci"][1] < 0 and v["delta"] <= MAX_DROP for v in gated)
    return {
        "dataset": base.dataset,
        "version": base.version,
        "baseline_run": base.run_id,
        "candidate_run": cand.run_id,
        "judge_fingerprint": fingerprint,
        "items": items,
        "verdict": "fail" if fail else "pass",
        "rule": RULE,
    }


def find_baseline(conn, dataset, version, prompt_sha256, gen_model, fingerprint) -> str | None:
    """A baseline run is reused only on equal V, prompt, model, fingerprint and status done."""
    row = conn.execute(
        "select run_id from eval.run"
        " where dataset = %s and version = %s and prompt_sha256 = %s and gen_model = %s"
        "   and judge_fingerprint = %s and status = 'done'"
        " order by finished_at desc limit 1",
        (dataset, version, prompt_sha256, gen_model, fingerprint),
    ).fetchone()
    return str(row[0]) if row else None


def load_run(conn, run_id: str) -> Run:
    dataset, version, fp, status = conn.execute(
        "select dataset, version, judge_fingerprint, status from eval.run where run_id = %s",
        (run_id,),
    ).fetchone()
    judgments: dict[str, dict[str, bool]] = {}
    for item_id, rubric_item, passed in conn.execute(
        "select item_id, rubric_item, pass from eval.judgment where run_id = %s", (run_id,)
    ):
        judgments.setdefault(item_id, {})[rubric_item] = passed
    if any(set(v) != set(ITEMS) for v in judgments.values()):
        raise ValueError(f"run {run_id} has items without all rubric judgments")
    return Run(str(run_id), dataset, version, fp, status, judgments)


def load_kappas(conn, fingerprint: str, label_set: str) -> dict[str, float]:
    rows = conn.execute(
        "select rubric_item, kappa from eval.calibration where fingerprint = %s and label_set = %s",
        (fingerprint, label_set),
    ).fetchall()
    return {item: float(k) for item, k in rows}
