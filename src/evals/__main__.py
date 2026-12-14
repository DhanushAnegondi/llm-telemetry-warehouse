"""python -m evals calibrate | freeze | gate (docs/interfaces.md section 14)."""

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
from evals.judge import Budget, BudgetExceeded, FingerprintMismatch, judge_version, load_prompt


def read_jsonl(path: Path) -> list[dict]:
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def usage_summary(log: Path) -> dict:
    lines = read_jsonl(log)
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


def cmd_calibrate(a) -> int:
    import anthropic

    labels, pair_rows = read_jsonl(a.labels), read_jsonl(a.pairs)
    label_set = a.labels.name.removesuffix(".jsonl")
    jv, system = judge_version()
    pair_system, pair_sha = load_prompt("pair-r1")
    for k in cal.ITEMS:
        rate = sum(r[k] for r in labels) / len(labels)
        low = not cal.PREVALENCE[0] <= rate <= cal.PREVALENCE[1]
        print(f"{k}: human pass rate {rate:.3f}" + (" LOW PREVALENCE" if low else ""))
    client = anthropic.Anthropic(max_retries=4, timeout=120.0, open_telemetry=False)
    budget = Budget(a.budget)
    log = a.out / "judge-calls.jsonl"
    log.unlink(missing_ok=True)
    systems = {"judge": system, "pair": pair_system}
    try:
        report = cal.calibrate(labels, pair_rows, jv, systems, client, budget, log, label_set)
    except FingerprintMismatch as e:
        print(f"blocked: {e}", file=sys.stderr)
        return 3
    except BudgetExceeded as e:
        print(f"over budget: {e}", file=sys.stderr)
        return 5
    run_at = datetime.now(UTC)
    commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True)
    report |= {
        "label_set": label_set,
        "pair_prompt_sha256": pair_sha,
        "run_at": run_at.isoformat(timespec="seconds"),
        "commit": commit.stdout.strip(),
        "command": "python -m evals " + " ".join(sys.argv[1:]),
        "sdk": anthropic.__version__,
        "python": sys.version.split()[0],
        "usage": usage_summary(log),
    }
    (a.out / "calibration.json").write_text(json.dumps(report, indent=1, default=str) + "\n")
    (a.out / "calibration.md").write_text(cal.markdown(report))
    if os.environ.get("PG_DSN"):
        import psycopg

        with psycopg.connect(os.environ["PG_DSN"]) as conn:
            cal.record(conn, report, label_set, run_at)
    for k, v in report["items"].items():
        lo, hi = v["kappa_ci"]
        print(f"{k}: kappa {v['kappa']:.3f} [{lo:.3f}, {hi:.3f}]")
    print(f"spent_usd {report['spent_usd']}")
    return 0


def cmd_freeze(a) -> int:
    import psycopg

    from evals.dedup import dedup
    from evals.freeze import freeze, record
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
        dv = freeze(kept, a.dataset, Path(os.environ["LTW_EVALS"]), meta, pats)
        record(conn, dv, meta)
    print(f"sampled {len(items)} masked {hits} kept {len(kept)}")
    print(f"{dv.dataset} v{dv.version} sha256 {dv.sha256} {dv.path}")
    return 0


def cmd_gate(a) -> int:
    import psycopg

    from evals.gate import gate, load_kappas, load_run

    with psycopg.connect(os.environ["PG_DSN"]) as conn:
        base, cand = load_run(conn, a.base), load_run(conn, a.cand)
        kappas = load_kappas(conn, a.fingerprint, a.label_set)
    try:
        res = gate(base, cand, a.fingerprint, kappas)
    except FingerprintMismatch as e:
        print(f"blocked: {e}", file=sys.stderr)
        return 3
    a.out.write_text(json.dumps(res, indent=1) + "\n")
    print(f"verdict {res['verdict']}")
    return 0 if res["verdict"] == "pass" else 1


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m evals")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("calibrate")
    c.add_argument("--labels", type=Path, required=True)
    c.add_argument("--pairs", type=Path, required=True, help="HelpSteer2 validation.jsonl.gz")
    c.add_argument("--out", type=Path, required=True)
    c.add_argument("--budget", type=float, default=5.0, help="USD cap per run (design: $5)")
    f = sub.add_parser("freeze")
    f.add_argument("--dataset", required=True)
    f.add_argument("--start", required=True)
    f.add_argument("--end", required=True)
    f.add_argument("--n", type=int, default=1000)
    f.add_argument("--seed-version", type=int, default=1)
    g = sub.add_parser("gate")
    g.add_argument("--base", required=True)
    g.add_argument("--cand", required=True)
    g.add_argument("--fingerprint", required=True)
    g.add_argument("--label-set", default="hs2-val-300-s1")
    g.add_argument("--out", type=Path, required=True)
    a = p.parse_args(argv)
    return {"calibrate": cmd_calibrate, "freeze": cmd_freeze, "gate": cmd_gate}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
