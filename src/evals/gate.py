"""Regression gate (D-010, design section 10): generate with the assistant, judge, compare.

Scores are never compared across judge fingerprints. A baseline run is reused only on equal
(dataset version, prompt sha256, generation model, judge fingerprint) and status done.
"""

import hashlib
import io
import json
import threading
import uuid
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import pyarrow.parquet as pq
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult

import genai
from assistant import agent
from evals import Item
from evals.calibrate import run_all
from evals.judge import ITEMS, Budget, BudgetExceeded, FingerprintMismatch, judge, judge_version
from evals.stats import bootstrap_ci

MIN_KAPPA = 0.7
MAX_DROP = -0.03
RULE = "fail if a gated item has ci_high < 0 and delta <= -0.03, or no item is gated"


@dataclass(frozen=True)
class Run:
    run_id: str
    dataset: str
    version: int
    prompt_version: str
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
    ids = sorted(set(base.judgments) & set(cand.judgments))  # an item a judge call lost
    if not ids:
        raise ValueError("no item was judged in both runs")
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
        "baseline": base.prompt_version,
        "candidate": cand.prompt_version,
        "baseline_run": base.run_id,
        "candidate_run": cand.run_id,
        "judge_fingerprint": fingerprint,
        "n_items": len(ids),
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
        "   and exists (select 1 from eval.judgment j where j.run_id = eval.run.run_id)"
        " order by finished_at desc limit 1",
        (dataset, version, prompt_sha256, gen_model, fingerprint),
    ).fetchone()
    return str(row[0]) if row else None


def load_run(conn, run_id: str) -> Run:
    dataset, version, prompt, fp, status = conn.execute(
        "select dataset, version, prompt_version, judge_fingerprint, status from eval.run"
        " where run_id = %s",
        (run_id,),
    ).fetchone()
    judgments: dict[str, dict[str, bool]] = {}
    for item_id, rubric_item, passed in conn.execute(
        "select item_id, rubric_item, pass from eval.judgment where run_id = %s", (run_id,)
    ):
        judgments.setdefault(item_id, {})[rubric_item] = passed
    if any(set(v) != set(ITEMS) for v in judgments.values()):
        raise ValueError(f"run {run_id} has items without all rubric judgments")
    return Run(str(run_id), dataset, version, prompt, fp, status, judgments)


def load_kappas(conn, fingerprint: str, label_set: str) -> dict[str, float]:
    rows = conn.execute(
        "select rubric_item, kappa from eval.calibration where fingerprint = %s and label_set = %s",
        (fingerprint, label_set),
    ).fetchall()
    return {item: float(k) for item, k in rows}


class RunBudget(Budget):
    """One dollar cap per gate run: generation at the assistant's prices (check/add are what
    assistant.agent.answer calls), judging at Sonnet's (reserve/settle). A generation call's
    reservation is held per thread from check until add, or release when the call raised."""

    def __init__(self, limit_usd) -> None:
        super().__init__(limit_usd)
        self.held = threading.local()

    def check(self, reserve: Decimal) -> None:
        self.reserve(reserve)
        self.held.usd = getattr(self.held, "usd", Decimal(0)) + reserve

    def add(self, usage: dict) -> None:
        self.release(agent.cost_usd(usage))

    def release(self, cost: Decimal = Decimal(0)) -> None:
        held, self.held.usd = getattr(self.held, "usd", Decimal(0)), Decimal(0)
        self.settle(held, cost)


class _Drop(SpanExporter):
    """Gate traffic is eval traffic: its spans must not reach the production marts."""

    def export(self, spans) -> SpanExportResult:
        return SpanExportResult.SUCCESS


def prompt_sha256(version: str) -> str:
    return hashlib.sha256(agent.load_system(version).encode()).hexdigest()


def load_items(conn, dataset: str, version: int, root: Path) -> list[Item]:
    """root is LTW_EVALS; the registered path is relative to it (interfaces section 8)."""
    row = conn.execute(
        "select path, sha256 from eval.dataset_version"
        " where dataset = %s and version = %s and deleted_at is null",
        (dataset, version),
    ).fetchone()
    if row is None:
        raise ValueError(f"{dataset} v{version} is not registered")
    data = (Path(root) / row[0]).read_bytes()
    if hashlib.sha256(data).hexdigest() != row[1]:
        raise ValueError(f"{dataset} v{version}: items.parquet differs from its registered sha256")
    return [Item(**r) for r in pq.read_table(io.BytesIO(data)).to_pylist()]


def turns(messages_json: str) -> list[dict]:
    """Text turns for the Messages API: start and end on a user turn, roles alternate.

    Empty turns are dropped, consecutive same-role turns are merged, and turns after the last
    user turn are cut. No user turn at all gives [].
    """
    out: list[dict] = []
    for m in json.loads(messages_json):
        text = "".join(p["content"] for p in m.get("parts", []) if p.get("type") == "text")
        role = m.get("role")
        if role not in ("user", "assistant") or not text:
            continue
        if out and out[-1]["role"] == role:
            out[-1]["content"] += "\n\n" + text
        elif out or role == "user":
            out.append({"role": role, "content": text})
    while out and out[-1]["role"] != "user":
        out.pop()
    return out


def _finish(conn, run_id, status: str, cost: Decimal) -> None:
    conn.execute(
        "update eval.run set status = %s, cost_usd = %s, finished_at = now() where run_id = %s",
        (status, cost, run_id),
    )


def run_prompt(
    conn,
    items,
    dataset,
    version,
    prompt_version,
    jv,
    system,
    client,
    budget,
    *,
    producer,
    log,
    workers=8,
) -> str:
    """Generate an answer per item with the assistant, judge it, write eval.run + eval.judgment.

    A stopped generation (refusal, truncation, step limit) fails every rubric item; an item whose
    judge call fails is left out and the gate compares the items judged in both runs.
    """
    run_id = uuid.uuid4()
    conn.execute(
        "insert into eval.run (run_id, dataset, version, prompt_version, prompt_sha256, gen_model,"
        " judge_fingerprint, status, started_at)"
        " values (%s, %s, %s, %s, %s, %s, %s, 'running', now())",
        (
            run_id,
            dataset,
            version,
            prompt_version,
            prompt_sha256(prompt_version),
            agent.MODEL,
            jv.fingerprint,
        ),
    )
    before = budget.spent

    def one(item: Item):
        *history, last = turns(item.messages_json) or [None]
        if last is None:
            return None
        prompt = last["content"]
        try:
            text = agent.answer(
                prompt, prompt_version, client, log, budget, producer=producer, history=history
            ).text
        except agent.Stopped as e:
            return item.item_id, dict.fromkeys(ITEMS, False), f"generation stopped: {e}"
        finally:
            budget.release()  # a call that raised before add holds no reservation
        j = judge(prompt, text, jv, client, budget, system, history)
        return item.item_id, j.verdict, j.rationale

    try:
        results = run_all(one, [(i,) for i in items], workers)
    except (FingerprintMismatch, BudgetExceeded) as e:
        status = "blocked" if isinstance(e, FingerprintMismatch) else "over_budget"
        _finish(conn, run_id, status, budget.spent - before)
        raise
    rows = [
        (run_id, item_id, k, verdict[k], rationale)
        for r in results
        if r is not None and not isinstance(r, Exception)
        for item_id, verdict, rationale in [r]
        for k in ITEMS
    ]
    skipped = results.count(None)
    print(
        f"{prompt_version}: {len(rows) // len(ITEMS)} of {len(items)} items judged,"
        f" {skipped} skipped (no user turn)"
    )
    if not rows:
        _finish(conn, run_id, "failed", budget.spent - before)
        raise RuntimeError(f"{prompt_version}: no item was judged")
    with conn.transaction():
        conn.cursor().executemany(
            "insert into eval.judgment (run_id, item_id, rubric_item, pass, rationale)"
            " values (%s, %s, %s, %s, %s)",
            rows,
        )
        _finish(conn, run_id, "done", budget.spent - before)
    return str(run_id)


def run_gate(
    conn,
    dataset,
    version,
    base_prompt,
    cand_prompt,
    client,
    *,
    rubric,
    label_set,
    budget_usd,
    log,
    out: Path,
    evals_root: Path,
    producer=None,
    workers=8,
    informational: bool = False,
) -> int:
    """Exit code: 0 pass, 1 regression or no gated item, 3 judge blocked, 5 over budget.

    informational (D-020): with no gated item, still generate and judge, and report every item's
    delta and CI; the verdict keeps the D-010 rule, so it stays fail.
    """
    jv, system = judge_version(rubric)
    fp = jv.fingerprint
    kappas = load_kappas(conn, fp, label_set)
    out.parent.mkdir(parents=True, exist_ok=True)
    gated = any(k >= MIN_KAPPA for k in kappas.values())
    if not gated and (not informational or not kappas):  # fail closed before spending
        res = {
            "dataset": dataset,
            "version": version,
            "baseline": base_prompt,
            "candidate": cand_prompt,
            "judge_fingerprint": fp,
            "label_set": label_set,
            "items": {k: {"kappa": v, "gated": False} for k, v in kappas.items()},
            "verdict": "fail",
            "rule": RULE,
        }
        out.write_text(json.dumps(res, indent=1) + "\n")
        print(f"verdict fail: no item with kappa >= {MIN_KAPPA} under {fp[:12]} on {label_set}")
        return 1
    items = load_items(conn, dataset, version, evals_root)
    budget = RunBudget(budget_usd)
    producer = producer or genai.setup("evals-gate", _Drop())
    args = (jv, system, client, budget)
    kw = {"producer": producer, "log": log, "workers": workers}
    try:
        base_sha = prompt_sha256(base_prompt)
        base_id = find_baseline(conn, dataset, version, base_sha, agent.MODEL, fp)
        if base_id is None:
            base_id = run_prompt(conn, items, dataset, version, base_prompt, *args, **kw)
        cand_id = run_prompt(conn, items, dataset, version, cand_prompt, *args, **kw)
    except FingerprintMismatch as e:
        print(f"blocked: {e}")
        return 3
    except BudgetExceeded as e:
        print(f"over budget: {e}")
        return 5
    except RuntimeError as e:  # a run with no judgment: status failed, no verdict
        print(f"failed: {e}")
        return 1
    res = gate(load_run(conn, base_id), load_run(conn, cand_id), fp, kappas)
    res |= {"label_set": label_set, "cost_usd": str(budget.spent)}
    if informational:
        res["mode"] = "informational"
    out.write_text(json.dumps(res, indent=1) + "\n")
    if informational:
        deltas = " ".join(
            f"{k} {v['delta']:.3f} [{v['ci'][0]:.3f}, {v['ci'][1]:.3f}]"
            for k, v in res["items"].items()
        )
        why = "" if gated else " (no gated item)"
        print(f"verdict {res['verdict']}{why}; informational deltas: {deltas}")
        print(f"spent_usd {budget.spent:.4f}")
    else:
        print(f"verdict {res['verdict']} spent_usd {budget.spent:.4f}")
    return 0 if res["verdict"] == "pass" else 1
