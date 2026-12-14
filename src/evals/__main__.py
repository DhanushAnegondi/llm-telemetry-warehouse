"""python -m evals labels | calibrate | record | freeze | gate (docs/interfaces.md section 14)."""

import argparse
import gzip
import json
import os
import statistics
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

from evals import calibrate as cal
from evals.judge import (
    MODEL,
    RUBRIC_VERSION,
    Budget,
    BudgetExceeded,
    FingerprintMismatch,
    judge_version,
    load_prompt,
)


def read_jsonl(path: Path) -> list[dict]:
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def client():
    import anthropic

    return anthropic.Anthropic(max_retries=4, timeout=120.0, open_telemetry=False)


def usage_summary(lines: list[dict]) -> dict:
    lat = sorted(x["latency_s"] for x in lines)
    tok = {
        k: sum(x["usage"][k] for x in lines)
        for k in ("input_tokens", "output_tokens", "cache_read_input_tokens")
    }
    return tok | {
        "calls": len(lines),
        "mean_cost_usd": statistics.mean(float(x["cost_usd"]) for x in lines),
        "p50_s": statistics.median(lat),
        "p95_s": statistics.quantiles(lat, n=20)[18],
    }


def write_page(out: Path) -> None:
    reports = [json.loads(p.read_text()) for p in sorted(out.glob("calibration-*.json"))]
    notes = [p.read_text() for p in sorted(out.glob("preregistration-*.md"))]
    extra = "".join("\n" + p.read_text() for p in sorted(out.glob("sensitivity-*.md")))
    (out / "calibration.md").write_text(cal.page(reports, notes) + extra)


def cmd_labels(a) -> int:
    used = [r for path in a.exclude for r in read_jsonl(path)]
    picked = cal.draw_labels(read_jsonl(a.raw), used, a.n, a.out.name.removesuffix(".jsonl"))
    lines = (json.dumps(r, sort_keys=True, ensure_ascii=False) for r in picked)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{a.out}: {len(picked)} rows, {len(used)} excluded")
    return 0


def cmd_anchors(a) -> int:
    """judge-{rubric}.md = the base rubric + anchors from a dev label set by the fixed rule."""
    from evals.judge import PROMPTS

    rows = cal.anchors(read_jsonl(a.labels))
    base, _ = load_prompt(f"judge-{a.base}")
    (PROMPTS / f"judge-{a.rubric}.md").write_text(cal.anchored_prompt(base, rows))
    print(f"judge-{a.rubric}.md: {len(rows)} anchors: " + " ".join(r["item_id"][:8] for r in rows))
    return 0


def cmd_sensitivity(a) -> int:
    """Kappa without the label items whose prompt is in the dev set or the anchors: no API call."""
    labels, dev = read_jsonl(a.labels), read_jsonl(a.dev)
    dev_prompts = {r["prompt"] for r in dev}
    anchor_prompts = {r["prompt"] for r in cal.anchors(dev)}
    drop = dev_prompts | anchor_prompts
    label_set = a.labels.name.removesuffix(".jsonl")
    got = cal.sensitivity(read_jsonl(a.log), labels, drop, a.rubric, label_set)
    left_out = sum(r["prompt"] in drop for r in labels)
    lines = [
        f"## {a.rubric} sensitivity (not pre-registered)",
        "",
        f"Kappa recomputed from the logged {a.rubric} verdicts on `{label_set}`, no API call,"
        f" leaving out the {left_out} items whose prompt appears in `{a.dev.stem}`"
        f" ({len(dev_prompts)} prompts) or among its {len(anchor_prompts)} anchor prompts."
        " Exploratory: the pre-registered numbers above stay the result.",
        "",
        "| judge model | rubric item | n | kappa |",
        "|---|---|---|---|",
    ]
    lines += [
        f"| {m} | {k} | {v['n']} | {v['kappa']:.3f} |"
        for m, ks in got.items()
        for k, v in ks.items()
    ]
    out = a.out / f"sensitivity-{label_set}-{a.rubric}.md"
    out.write_text("\n".join(lines) + "\n")
    write_page(a.out)
    print(out.read_text())
    return 0


def cmd_calibrate(a) -> int:
    import anthropic

    labels = read_jsonl(a.labels)
    pair_rows = read_jsonl(a.pairs) if a.pairs else None
    label_set = a.labels.name.removesuffix(".jsonl")
    tag = "" if a.model == MODEL else f"-{a.model}"
    report_path = a.out / f"calibration-{label_set}-{a.rubric}{tag}.json"
    if a.pairs_only:
        report_path = a.pairs_only
        labels = []
    elif report_path.exists():
        print(f"{report_path} exists: one calibration per label set and rubric", file=sys.stderr)
        return 2
    jv, system = judge_version(a.rubric, a.model)
    pair_system, pair_sha = load_prompt("pair-r1")
    for k in cal.ITEMS if labels else ():
        rate = sum(r[k] for r in labels) / len(labels)
        low = not cal.PREVALENCE[0] <= rate <= cal.PREVALENCE[1]
        print(f"{k}: human pass rate {rate:.3f}" + (" LOW PREVALENCE" if low else ""))
    budget = Budget(a.budget)
    log = a.out / "judge-calls.jsonl"
    systems = {"judge": system, "pair": pair_system}
    try:
        report = cal.calibrate(labels, pair_rows, jv, systems, client(), budget, log, label_set)
    except FingerprintMismatch as e:
        print(f"blocked: {e}", file=sys.stderr)
        return 3
    except BudgetExceeded as e:
        print(f"over budget: {e}", file=sys.stderr)
        return 5
    mine = [
        x
        for x in read_jsonl(log)
        if (x.get("label_set"), x.get("rubric"), x["model"]) == (label_set, a.rubric, a.model)
    ]
    commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True)
    if a.pairs_only:  # add the position measurement to the point run's report
        point = json.loads(report_path.read_text())
        if point.get("position") or point["fingerprint"] != jv.fingerprint:
            print(f"{report_path}: has a position result or another fingerprint", file=sys.stderr)
            return 2
        point |= {
            "position": report["position"],
            "position_pairs_seed": label_set,
            "position_spent_usd": report["spent_usd"],
            "position_run_at": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        report_path.write_text(json.dumps(point, indent=1, default=str) + "\n")
        write_page(a.out)
        print(f"position {point['position']} spent_usd {report['spent_usd']}")
        return 0
    report |= {
        "label_set": label_set,
        "pair_prompt_sha256": pair_sha if pair_rows else None,
        "run_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "commit": commit.stdout.strip(),
        "command": "python -m evals " + " ".join(sys.argv[1:]),
        "sdk": anthropic.__version__,
        "python": sys.version.split()[0],
        "usage": usage_summary(mine),
    }
    report_path.write_text(json.dumps(report, indent=1, default=str) + "\n")
    write_page(a.out)
    for k, v in report["items"].items():
        lo, hi = v["kappa_ci"]
        print(f"{k}: kappa {v['kappa']:.3f} [{lo:.3f}, {hi:.3f}]")
    print(f"spent_usd {report['spent_usd']}")
    return 0


def cmd_record(a) -> int:
    """Calibration reports -> eval.judge_version and eval.calibration (PG_DSN, app role)."""
    import psycopg

    with psycopg.connect(os.environ["PG_DSN"]) as conn:
        for path in a.reports:
            r = json.loads(path.read_text())
            cal.record(conn, r, r["label_set"], r["run_at"])
            print(f"recorded {r['label_set']} {r['rubric_version']} {r['fingerprint']}")
    return 0


def cmd_freeze(a) -> int:
    import psycopg

    from evals.dedup import dedup
    from evals.freeze import freeze, max_version, record
    from evals.sample import redact, sample
    from telemetry.lander import COLLECTOR_CONFIG
    from telemetry.pii import patterns

    pats = patterns(COLLECTOR_CONFIG)
    seed = f"{a.dataset}:{a.seed_version}"
    meta = {
        "sampler": {
            "seed": seed,
            "floor": 10,
            "n": a.n,
            "strata": ["feature", "model", "turn_bucket", "long_output", "redacted", "error"],
            "minhash": {"num_perm": 128, "threshold": 0.8, "shingle": "word3|char5"},
        },
        "source_window": [a.start, a.end],
    }
    with psycopg.connect(os.environ["PG_DSN"]) as conn:
        items = sample(conn, Path(os.environ["LTW_PAYLOADS"]), a.n, seed, (a.start, a.end))
        items, hits = redact(items, pats)
        kept = dedup(items)
        root, floor = Path(os.environ["LTW_EVALS"]), max_version(conn, a.dataset)
        dv = freeze(kept, a.dataset, root, meta, pats, floor)
        record(conn, dv, meta)
    print(f"sampled {len(items)} masked {hits} kept {len(kept)}")
    print(f"{dv.dataset} v{dv.version} sha256 {dv.sha256} {dv.path}")
    return 0


def cmd_gate(a) -> int:
    import psycopg

    from evals.gate import run_gate

    data = Path(os.environ.get("LTW_DATA", "data"))
    out = a.out or Path(f"docs/evidence/gate-{a.dataset}-v{a.version}-{a.candidate_prompt}.json")
    with psycopg.connect(os.environ["PG_DSN"], autocommit=True) as conn:
        return run_gate(
            conn,
            a.dataset,
            a.version,
            a.baseline_prompt,
            a.candidate_prompt,
            client(),
            rubric=a.rubric,
            label_set=a.label_set,
            budget_usd=a.budget,
            log=data / "evals" / "gate-usage.jsonl",
            out=out,
            evals_root=Path(os.environ["LTW_EVALS"]),
            informational=a.informational,
        )


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m evals")
    sub = p.add_subparsers(dest="cmd", required=True)
    lb = sub.add_parser("labels", help="draw a new label set that shares no item with --exclude")
    lb.add_argument("--raw", type=Path, required=True, help="HelpSteer2 validation.jsonl.gz")
    lb.add_argument("--exclude", type=Path, nargs="*", default=[])
    lb.add_argument("--n", type=int, default=300)
    lb.add_argument("--out", type=Path, required=True, help="seed = file stem")
    c = sub.add_parser("calibrate")
    c.add_argument("--labels", type=Path, required=True)
    c.add_argument("--pairs", type=Path, help="HelpSteer2 validation.jsonl.gz: position bias")
    c.add_argument("--rubric", default=RUBRIC_VERSION)
    c.add_argument("--model", default=MODEL, help="judge model id")
    c.add_argument("--pairs-only", type=Path, help="report JSON of this fingerprint to add to")
    c.add_argument("--out", type=Path, required=True)
    c.add_argument("--budget", type=float, default=5.0, help="USD cap per run (design: $5)")
    an = sub.add_parser("anchors")
    an.add_argument("--labels", type=Path, required=True, help="dev label set (s1)")
    an.add_argument("--base", default="r2")
    an.add_argument("--rubric", default="r3")
    se = sub.add_parser("sensitivity", help="kappa from logged verdicts, overlap left out")
    se.add_argument("--labels", type=Path, required=True)
    se.add_argument("--dev", type=Path, required=True, help="dev label set the anchors came from")
    se.add_argument("--rubric", default="r3")
    se.add_argument("--log", type=Path, required=True, help="judge-calls.jsonl")
    se.add_argument("--out", type=Path, required=True)
    r = sub.add_parser("record")
    r.add_argument("reports", type=Path, nargs="+")
    f = sub.add_parser("freeze")
    f.add_argument("--dataset", required=True)
    f.add_argument("--start", required=True)
    f.add_argument("--end", required=True)
    f.add_argument("--n", type=int, default=1000)
    f.add_argument("--seed-version", type=int, default=1)
    g = sub.add_parser("gate")
    g.add_argument("--dataset", required=True)
    g.add_argument("--version", type=int, required=True)
    g.add_argument("--baseline-prompt", required=True)
    g.add_argument("--candidate-prompt", required=True)
    g.add_argument("--rubric", default=RUBRIC_VERSION)
    g.add_argument("--label-set", default="hs2-val-300-s2")
    g.add_argument("--budget", type=float, default=15.0, help="USD cap per gate run")
    g.add_argument("--out", type=Path)
    g.add_argument(
        "--informational",
        action="store_true",
        help="D-020: judge and report deltas even with no gated item (verdict unchanged)",
    )
    a = p.parse_args(argv)
    cmds = {
        "labels": cmd_labels,
        "anchors": cmd_anchors,
        "calibrate": cmd_calibrate,
        "record": cmd_record,
        "sensitivity": cmd_sensitivity,
        "freeze": cmd_freeze,
        "gate": cmd_gate,
    }
    return cmds[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
