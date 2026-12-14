"""Judge calibration against HelpSteer2 human labels (design section 10, D-010).

Per rubric item: Cohen's kappa with a 95% percentile bootstrap CI; length bias over verbosity
tertiles; position bias from pairwise judgments of 100 prompts in both orders.
"""

import json
import random
import threading
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path

from evals.judge import ITEMS, BudgetExceeded, FingerprintMismatch, envelope, judge, prefer
from evals.stats import bootstrap_ci, kappa

MIN_KAPPA = 0.7
PREVALENCE = (0.10, 0.90)  # outside: kappa is unstable, flagged before the run
N_RESAMPLES = 9999
N_PAIRS = 100
RAW = {"answers_request": "helpfulness", "correct": "correctness", "coherent": "coherence"}


def _mean(xs) -> float:
    return sum(xs) / len(xs)


def position_stats(pairs: list[tuple[str, str]]) -> tuple[float, float]:
    """pairs: (verdict with x shown as A, verdict with y shown as A).

    Consistent when the same response wins both orders; first_win = share of verdicts "A".
    """
    consistency = sum(a != b for a, b in pairs) / len(pairs)
    first_win = sum((a == "A") + (b == "A") for a, b in pairs) / (2 * len(pairs))
    return consistency, first_win


def by_score(scores: list[int], judge_: list[bool]) -> dict[str, list[int]]:
    """Judge passes and count per human 0-4 score: where the disagreements sit."""
    return {
        str(h): [sum(j for s, j in zip(scores, judge_, strict=True) if s == h), scores.count(h)]
        for h in range(5)
    }


def tertiles(keys: list) -> list[str]:
    order = sorted(range(len(keys)), key=lambda i: keys[i])
    out = [""] * len(keys)
    for rank, i in enumerate(order):
        out[i] = ("bottom", "mid", "top")[rank * 3 // len(keys)]
    return out


def length_bias(t: list[str], judge_: list[bool], human: list[bool]) -> float:
    """(judge - human pass rate) in the top verbosity tertile minus the same in the bottom."""

    def gap(name: str) -> float:
        ix = [i for i, x in enumerate(t) if x == name]
        return _mean([judge_[i] - human[i] for i in ix])

    return gap("top") - gap("bottom")


def pick_pairs(rows: list[dict], n: int, seed: str) -> list[tuple[dict, dict]]:
    """HelpSteer2 has two responses per prompt; a seeded choice of n prompts."""
    by_prompt: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_prompt[r["prompt"]].append(r)
    prompts = sorted(p for p, rs in by_prompt.items() if len(rs) >= 2)
    return [tuple(by_prompt[p][:2]) for p in random.Random(seed).sample(prompts, n)]


def draw_labels(rows: list[dict], earlier: list[dict], n: int, seed: str) -> list[dict]:
    """A label set drawn like scripts/build_labels.py (stratified on helpfulness), from the rows
    that share neither item nor prompt with `earlier` label rows: no sibling response leaks."""
    # repo-root data tooling, not packaged: imported only by the `labels` command
    from scripts.build_labels import item as label_row
    from scripts.build_labels import stratified_sample

    ids, prompts = {r["item_id"] for r in earlier}, {r["prompt"] for r in earlier}
    fresh = [r for r in rows if label_row(r)["item_id"] not in ids and r["prompt"] not in prompts]
    return [label_row(r) for r in stratified_sample(fresh, n, seed)]


def sensitivity(
    calls: list[dict], labels: list[dict], drop: set[str], rubric: str, label_set: str
) -> dict:
    """Kappa per model and rubric item from logged point verdicts (no API call), leaving out the
    labels whose prompt is in `drop`."""
    keep = {r["item_id"]: r for r in labels if r["prompt"] not in drop}
    by_model: dict[str, dict] = defaultdict(dict)
    for c in calls:
        if (c["kind"], c.get("rubric"), c.get("label_set")) == ("point", rubric, label_set):
            if c["item_id"] in keep:
                by_model[c["model"]][c["item_id"]] = c["verdict"]
    return {
        m: {
            k: {
                "n": len(got),
                "kappa": kappa([v[k] for v in got.values()], [keep[i][k] for i in got]),
            }
            for k in ITEMS
        }
        for m, got in sorted(by_model.items())
    }


def run_all(fn, args: list, workers: int) -> list:
    """Map fn over args on a pool. A budget or fingerprint stop cancels the rest and raises;
    any other failure of one call is kept as that call's result."""
    stop = threading.Event()  # set by the first budget or fingerprint stop, seen by every worker
    first_stop: list[Exception] = []  # appended before stop is set, so a stopped worker finds it

    def guarded(*a):
        if stop.is_set():
            raise BudgetExceeded("stopped: another call hit a budget or fingerprint stop")
        try:
            return fn(*a)
        except (BudgetExceeded, FingerprintMismatch) as e:
            first_stop.append(e)
            stop.set()
            raise

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(guarded, *a) for a in args]
        out = []
        for f in futures:
            try:
                out.append(f.result())
            except (BudgetExceeded, FingerprintMismatch):
                pool.shutdown(cancel_futures=True)
                raise first_stop[0] from None
            except Exception as e:  # noqa: BLE001 - one bad call is reported, not fatal
                out.append(e)
        return out


def calibrate(
    labels: list[dict],
    pair_rows: list[dict],
    jv,
    systems: dict[str, str],
    client,
    budget,
    log: Path,
    seed: str,
    workers: int = 8,
) -> dict:
    lock = threading.Lock()
    log.parent.mkdir(parents=True, exist_ok=True)

    def logged(kind: str, key: str, j, verdict: dict | None = None) -> None:
        line = {
            "label_set": seed,
            "rubric": jv.rubric_version,
            "kind": kind,
            "item_id": key,
            "response_id": j.response_id,
            "model": jv.model,
            "usage": j.usage,
            "cost_usd": str(j.cost_usd),
            "latency_s": round(j.latency_s, 3),
        }
        if verdict is not None:  # kept for reading disagreements; the log stays out of git
            line |= {"verdict": verdict, "rationale": j.rationale}
        with lock, log.open("a", encoding="utf-8") as f:
            f.write(json.dumps(line) + "\n")

    def one(row: dict):
        j = judge(row["prompt"], row["response"], jv, client, budget, systems["judge"])
        logged("point", row["item_id"], j, j.verdict)
        return j

    def both_orders(x: dict, y: dict):
        sys_ = systems["pair"]
        key = f"{x.get('item_id')}|{y.get('item_id')}"
        first, j1 = prefer(x["prompt"], x["response"], y["response"], jv, client, budget, sys_)
        logged("pair", f"{key}:xy", j1, {"better": first})
        second, j2 = prefer(x["prompt"], y["response"], x["response"], jv, client, budget, sys_)
        logged("pair", f"{key}:yx", j2, {"better": second})
        return first, second

    items, failed = {}, []
    if labels:  # empty: a pairs-only run (position bias of a judge model)
        human_rate = {k: _mean([r[k] for r in labels]) for k in ITEMS}
        results = run_all(one, [(r,) for r in labels], workers)
        ok = []
        for r, j in zip(labels, results, strict=True):
            if isinstance(j, Exception):
                failed.append(f"{r['item_id']}: {type(j).__name__}: {j}")
            else:
                ok.append((r, j))
        if not ok:
            raise RuntimeError(f"every judge call failed, first: {failed[0]}")
        t = tertiles([(r["verbosity"], len(r["response"]), r["item_id"]) for r, _ in ok])

        for k in ITEMS:
            jl = [j.verdict[k] for _, j in ok]
            hl = [r[k] for r, _ in ok]
            lo, hi = bootstrap_ci(kappa, [jl, hl], N_RESAMPLES, f"{seed}:{k}")
            lb_lo, lb_hi = bootstrap_ci(length_bias, [t, jl, hl], N_RESAMPLES, f"{seed}:lb:{k}")
            kap = kappa(jl, hl)
            items[k] = {
                "n": len(jl),
                "kappa": kap,
                "kappa_ci": [lo, hi],
                "agreement": _mean([a == b for a, b in zip(jl, hl, strict=True)]),
                "table": {
                    "judge_true_human_true": sum(a and b for a, b in zip(jl, hl, strict=True)),
                    "judge_true_human_false": sum(a and not b for a, b in zip(jl, hl, strict=True)),
                    "judge_false_human_true": sum(b and not a for a, b in zip(jl, hl, strict=True)),
                    "judge_false_human_false": sum(
                        not (a or b) for a, b in zip(jl, hl, strict=True)
                    ),
                },
                "judge_pass_rate": _mean(jl),
                "human_pass_rate": _mean(hl),
                "human_pass_rate_all": human_rate[k],
                "low_prevalence": not PREVALENCE[0] <= human_rate[k] <= PREVALENCE[1],
                "length_bias": length_bias(t, jl, hl),
                "length_bias_ci": [lb_lo, lb_hi],
                "passed": kap >= MIN_KAPPA,
                "judge_pass_by_human_score": by_score([r[RAW[k]] for r, _ in ok], jl),
            }

    position = None  # the pairwise prompt is not part of the fingerprint: measured once
    if pair_rows:
        pairs = pick_pairs(pair_rows, N_PAIRS, seed)
        verdicts = [v for v in run_all(both_orders, pairs, workers) if not isinstance(v, Exception)]
        pair_failed = N_PAIRS - len(verdicts)
        if not verdicts:
            raise RuntimeError("every pairwise judge call failed")
        v1, v2 = [a for a, _ in verdicts], [b for _, b in verdicts]
        cons, first = position_stats(verdicts)
        position = {
            "n_pairs": len(verdicts),
            "failed_pairs": pair_failed,
            "consistency": cons,
            "consistency_ci": bootstrap_ci(
                lambda a, b: position_stats(list(zip(a, b, strict=True)))[0],
                [v1, v2],
                N_RESAMPLES,
                f"{seed}:pos",
            ),
            "first_position_win_rate": first,
            "first_position_win_rate_ci": bootstrap_ci(
                lambda a, b: position_stats(list(zip(a, b, strict=True)))[1],
                [v1, v2],
                N_RESAMPLES,
                f"{seed}:first",
            ),
        }
    return {
        "fingerprint": jv.fingerprint,
        "judge_model": jv.model,
        "prompt_sha256": jv.prompt_sha256,
        "rubric_version": jv.rubric_version,
        "params": jv.params,
        "n_labels": len(labels),
        "failed_items": failed,
        "items": items,
        "position": position,
        "spent_usd": str(budget.spent.quantize(Decimal("0.0001"))),
        "budget_usd": str(budget.limit),
    }


def record(conn, report: dict, label_set: str, run_at) -> None:
    """eval.judge_version once per fingerprint, then one eval.calibration row per item."""
    conn.execute(
        "insert into eval.judge_version (fingerprint, judge_model, prompt_sha256, rubric_version,"
        " params) values (%s, %s, %s, %s, %s) on conflict (fingerprint) do nothing",
        (
            report["fingerprint"],
            report["judge_model"],
            report["prompt_sha256"],
            report["rubric_version"],
            json.dumps(report["params"]),
        ),
    )
    for k, v in report["items"].items():
        conn.execute(
            "insert into eval.calibration (fingerprint, rubric_item, label_set, n, kappa,"
            " kappa_ci_low, kappa_ci_high, judge_pass_rate, human_pass_rate, low_prevalence,"
            " position_consistency, length_bias, length_bias_ci_low, length_bias_ci_high,"
            " passed, run_at)"
            " values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                report["fingerprint"],
                k,
                label_set,
                v["n"],
                round(v["kappa"], 4),
                round(v["kappa_ci"][0], 4),
                round(v["kappa_ci"][1], 4),
                round(v["judge_pass_rate"], 4),
                round(v["human_pass_rate"], 4),
                v["low_prevalence"],
                round(report["position"]["consistency"], 4) if report["position"] else None,
                round(v["length_bias"], 4),
                round(v["length_bias_ci"][0], 4),
                round(v["length_bias_ci"][1], 4),
                v["passed"],
                run_at,
            ),
        )


def section(r: dict) -> str:
    pos, use = r["position"], r["usage"]
    lines = [
        f"## {r['label_set']}, rubric {r['rubric_version']}, {r['judge_model']}"
        f" (measured {r['run_at']})",
        "",
        f"Judge `{r['judge_model']}` (model id as returned by the API on every call), rubric"
        f" `{r['rubric_version']}`, params `{json.dumps(r['params'], sort_keys=True)}`.",
        f"Fingerprint `{r['fingerprint']}`; judge prompt sha256 `{r['prompt_sha256']}`;"
        f" pairwise prompt sha256 `{r['pair_prompt_sha256']}`.",
        f"Labels: {r['n_labels']} HelpSteer2 validation rows, binary at >= 3 (D-010);"
        f" {len(r['failed_items'])} judge calls failed and are left out.",
        f"Commit `{r['commit']}`; command `{r['command']}`; anthropic {r['sdk']}; seed"
        f" `{r['label_set']}`; CIs are 95% percentile bootstrap, {N_RESAMPLES} resamples.",
        "",
        "### Agreement with human labels (Cohen's kappa, judge vs human)",
        "",
        "| Item | n | kappa | 95% CI | raw agreement | judge pass | human pass | low prevalence"
        " | passed (kappa >= 0.7) |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for k, v in r["items"].items():
        lo, hi = v["kappa_ci"]
        lines.append(
            f"| {k} | {v['n']} | {v['kappa']:.3f} | [{lo:.3f}, {hi:.3f}] | {v['agreement']:.3f}"
            f" | {v['judge_pass_rate']:.3f} | {v['human_pass_rate']:.3f} | {v['low_prevalence']}"
            f" | {v['passed']} |"
        )
    gated = [k for k, v in r["items"].items() if v["passed"]]
    lines += [
        "",
        f"Gate under this fingerprint: items with kappa >= {MIN_KAPPA}:"
        + (f" {', '.join(gated)}." if gated else " none, so the D-010 gate fails closed."),
    ]
    lines += ["", "Judge passes / items per human score 0-4 (a pass means a human score >= 3):", ""]
    for k, v in r["items"].items():
        b = v.get("judge_pass_by_human_score")
        cells = ", ".join(f"{h}: {p}/{n}" for h, (p, n) in b.items()) if b else "not recorded"
        lines.append(f"- {k}: {cells}")
    lines += ["", "2x2 tables (judge / human):", ""]
    for k, v in r["items"].items():
        t = v["table"]
        lines.append(
            f"- {k}: TT {t['judge_true_human_true']}, TF {t['judge_true_human_false']},"
            f" FT {t['judge_false_human_true']}, FF {t['judge_false_human_false']}"
        )
    c = r["items"]["coherent"]["table"]
    neg = c["judge_true_human_false"] + c["judge_false_human_false"]
    lines += [
        "",
        f"`coherent`: humans mark {neg} of {r['items']['coherent']['n']} responses incoherent."
        " With a positive rate this high, chance agreement p_e is close to 1, so a few"
        " disagreements on the rare negatives move kappa a lot and its CI is wide. Kappa here can"
        f" show whether the judge finds those {neg} negatives (it agreed on"
        f" {c['judge_false_human_false']}); it cannot show judge quality on typical, coherent"
        " responses, and raw agreement is inflated by prevalence. Read both, never one alone.",
        "",
        "### Length bias",
        "",
        "(judge pass rate - human pass rate) in the top verbosity tertile minus the same in the"
        " bottom tertile (tertiles by HelpSteer2 verbosity, then response length). Positive ="
        " the judge favours long responses more than humans do.",
        "",
        "| Item | length bias | 95% CI |",
        "|---|---|---|",
    ]
    for k, v in r["items"].items():
        lo, hi = v["length_bias_ci"]
        lines.append(f"| {k} | {v['length_bias']:+.3f} | [{lo:+.3f}, {hi:+.3f}] |")
    lines += ["", "### Position bias", ""]
    if r.get("position_note"):
        lines.append(r["position_note"])
    elif not pos:
        lines.append("Not measured for this fingerprint (pre-registered: once per judge model,")
        lines.append("pairwise prompt `pair-r1`; Sonnet 5.5 was measured in the r1 run).")
    else:
        cl, ch = pos["consistency_ci"]
        fl, fh = pos["first_position_win_rate_ci"]
        lines += [
            f'{pos["n_pairs"]} HelpSteer2 prompts with two responses, judged "which is more'
            f' helpful" in both orders ({pos["failed_pairs"]} pairs failed).',
            f"- consistency (same response wins both orders): {pos['consistency']:.3f}"
            f" [{cl:.3f}, {ch:.3f}]",
            f"- first-position win rate (0.5 = no position preference):"
            f" {pos['first_position_win_rate']:.3f} [{fl:.3f}, {fh:.3f}]",
        ]
    if r.get("position_spent_usd") and pos:
        lines.append(
            f"- separate pairwise run {r['position_run_at']}, pairs seed"
            f" `{r['position_pairs_seed']}`, spent ${r['position_spent_usd']}"
        )
    lines += [
        "",
        "### Cost and latency",
        "",
        f"- calls {use['calls']}, input tokens {use['input_tokens']}, output tokens"
        f" {use['output_tokens']}, cache read {use['cache_read_input_tokens']}",
        f"- spent ${r['spent_usd']} of the ${r['budget_usd']} cap; mean"
        f" ${use['mean_cost_usd']:.5f} per call",
        f"- latency p50 {use['p50_s']:.2f} s, p95 {use['p95_s']:.2f} s",
    ]
    if r["failed_items"]:
        lines += ["", "### Failed judge calls", ""] + [f"- {f}" for f in r["failed_items"]]
    return "\n".join(lines) + "\n"


def page(reports: list[dict], notes: list[str] = ()) -> str:
    """calibration.md: a summary row per (label set, rubric), then one section each."""
    head = [
        "# Judge calibration",
        "",
        "Target: kappa >= 0.7 per rubric item (design section 10), fixed before any run. The gate"
        " (D-010) uses only items at or above it under the gating fingerprint and fails closed"
        " when there is none. Human labels: HelpSteer2 attribute >= 3, never moved.",
        "",
        "| Label set | Rubric | Fingerprint | "
        + " | ".join(f"{k} kappa [95% CI]" for k in ITEMS)
        + " | Spent |",
        "|---|---|---|" + "---|" * len(ITEMS) + "---|",
    ]
    for r in reports:
        cells = [
            f"{r['items'][k]['kappa']:.3f} [{r['items'][k]['kappa_ci'][0]:.3f},"
            f" {r['items'][k]['kappa_ci'][1]:.3f}]"
            for k in ITEMS
        ]
        head.append(
            f"| {r['label_set']} | {r['rubric_version']}, {r['judge_model']}"
            f" | `{r['fingerprint'][:12]}` | " + " | ".join(cells) + f" | ${r['spent_usd']} |"
        )
    body = [*notes, *(section(r) for r in reports)]
    return "\n".join(head) + "\n\n" + "\n".join(body)


def anchors(rows: list[dict], max_chars: int = 1500) -> list[dict]:
    """Fixed rule, no hand picking: per rubric item and human level 4, 3, 2 (both sides of the
    >= 3 bar), the first unused row in item_id order at that level whose prompt + response fit
    in max_chars. A level with no such row is skipped."""
    ordered = sorted(rows, key=lambda r: r["item_id"])
    chosen: list[dict] = []
    for k in ITEMS:
        for level in (4, 3, 2):
            for r in ordered:
                short = len(r["prompt"]) + len(r["response"]) <= max_chars
                if r[RAW[k]] == level and short and r not in chosen:
                    chosen.append(r)
                    break
    return chosen


def anchored_prompt(base: str, rows: list[dict]) -> str:
    parts = [
        base.rstrip("\n"),
        "",
        "Examples rated by the annotators, from a separate set. Each shows the human level per item"
        " and the answer it implies. Grade the response you are given the same way.",
        "",
    ]
    for r in rows:
        levels = ", ".join(
            f"{k} {r[RAW[k]]} -> {'true' if r[RAW[k]] >= 3 else 'false'}" for k in ITEMS
        )
        parts += [
            "<example>",
            envelope("prompt", r["prompt"]),
            envelope("response", r["response"]),
            f"human levels: {levels}",
            "</example>",
            "",
        ]
    return "\n".join(parts)
