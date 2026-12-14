"""M1.10 mutation check: one mutation per test assertion; apply, run, expect a fail, restore.

Run from the repo root: python3 docs/evidence/M1.10/mutate.py
"""

import os
import subprocess
import sys
from pathlib import Path

M = [
    (
        "stats",
        "else (p_o - p_e) / (1 - p_e)",
        "else (p_o - p_e) / (1 + p_e)",
        "test_stats.py::test_kappa_on_a_hand_made_2x2_table",
    ),
    (
        "stats",
        "p_e = pa * pb + (1 - pa) * (1 - pb)",
        "p_e = pa * pb",
        "test_stats.py::test_kappa_is_one_on_full_agreement_and_zero_at_chance",
    ),
    (
        "stats",
        "rng = random.Random(seed)",
        "rng = random.Random()",
        "test_stats.py::test_bootstrap_ci_is_deterministic_for_a_seed",
    ),
    (
        "stats",
        "v = stat(*([c[i] for i in ix] for c in cols))",
        "v = stat(*([c[rng.randrange(n)] for _ in ix] for c in cols))",
        "test_stats.py::test_bootstrap_resamples_columns_as_pairs",
    ),
    (
        "stats",
        "tail = (1 - level) / 2",
        "tail = 1 - level",
        "test_stats.py::test_bootstrap_percentile_ci_matches_the_normal_approximation",
    ),
    (
        "dedup",
        "if same >= threshold:",
        "if same >= 2:",
        "test_dedup.py::test_two_near_identical_texts_keep_the_first",
    ),
    (
        "dedup",
        "minhash_cluster=len(kept)",
        "minhash_cluster=0",
        "test_dedup.py::test_two_different_texts_are_both_kept_in_distinct_clusters",
    ),
    (
        "dedup",
        "if len(words) > 1:",
        "if True:",
        "test_dedup.py::test_text_without_spaces_uses_character_shingles",
    ),
    (
        "dedup",
        "parent[max(ri, rj)] = min(ri, rj)",
        "parent[min(ri, rj)] = max(ri, rj)",
        "test_dedup.py::test_two_near_identical_texts_keep_the_first",
    ),
    (
        "freeze",
        'if manifest["sha256"] == digest:',
        "if False:",
        "test_freeze.py::test_freeze_twice_gives_the_same_version_and_sha",
    ),
    (
        "freeze",
        "for i in sorted(items, key=lambda i: i.item_id)",
        "for i in items",
        "test_freeze.py::test_freeze_twice_gives_the_same_version_and_sha",
    ),
    (
        "freeze",
        "    if hits:\n",
        "    if False:\n",
        "test_freeze.py::test_an_item_with_a_pii_hit_is_refused",
    ),
    (
        "freeze",
        '"parent_version": last',
        '"parent_version": None',
        "test_freeze.py::test_a_changed_item_makes_a_new_version_and_leaves_the_old_one",
    ),
    (
        "judge",
        "key = [self.model, self.prompt_sha256",
        "key = [self.prompt_sha256",
        "test_judge.py::test_fingerprint_changes_with_model_prompt_and_rubric",
    ),
    (
        "judge",
        "if resp.model != jv.model:",
        "if False:",
        "test_judge.py::test_a_silently_swapped_judge_model_is_refused",
    ),
    (
        "judge",
        '"output": 10}',
        '"output": 15}',
        "test_judge.py::test_judge_returns_the_verdict_and_prices_the_call",
    ),
    (
        "judge",
        "budget.reserve(reserve)",
        "budget.reserve(Decimal(0))",
        "test_judge.py::test_budget_refuses_before_the_call",
    ),
    (
        "judge",
        "text.replace('<', '&lt;')",
        "text",
        "test_judge.py::test_untrusted_text_cannot_close_the_envelope",
    ),
    (
        "judge",
        'if resp.stop_reason != "end_turn":',
        "if False:",
        "test_judge.py::test_a_truncated_or_invalid_verdict_raises",
    ),
    (
        "judge",
        "if not isinstance(data[k], kind) or ",
        "if ",
        "test_judge.py::test_a_truncated_or_invalid_verdict_raises",
    ),
    (
        "gate",
        'v["ci"][1] < 0 and v["delta"]',
        'v["ci"][1] < 0 or v["delta"]',
        "test_gate.py::test_small_drop_with_ci_below_zero_passes_on_the_delta_rule",
    ),
    (
        "gate",
        "fail = not gated or any(",
        "fail = any(",
        "test_gate.py::test_no_gated_item_fails_closed",
    ),
    (
        "gate",
        "gated = kap >= MIN_KAPPA",
        "gated = True",
        "test_gate.py::test_regression_on_an_ungated_item_does_not_fail",
    ),
    ("gate", "MAX_DROP = -0.03", "MAX_DROP = -0.2", "test_gate.py::test_planted_regression_fails"),
    (
        "gate",
        "if r.judge_fingerprint != fingerprint:",
        "if False:",
        "test_gate.py::test_scores_from_another_fingerprint_are_refused",
    ),
    (
        "gate",
        'if r.status != "done":',
        "if False:",
        "test_gate.py::test_a_baseline_that_is_not_done_is_refused",
    ),
    (
        "gate",
        "fail = not gated or any(",
        "fail = True or any(",
        "test_gate.py::test_no_op_candidate_passes",
    ),
    (
        "sample",
        '"long" if row["max_call_output_tokens"] >= LONG_OUTPUT',
        '"long" if row["max_call_output_tokens"] > LONG_OUTPUT',
        "test_sample.py::test_stratum_has_the_six_fields_of_interfaces_13",
    ),
    (
        "sample",
        "t <= 7 else",
        "t <= 8 else",
        "test_sample.py::test_stratum_has_the_six_fields_of_interfaces_13",
    ),
    (
        "sample",
        "max(take[k], floor)",
        "take[k]",
        "test_sample.py::test_allocation_is_proportional_with_a_floor",
    ),
    ("sample", "[:spare]", "[:0]", "test_sample.py::test_allocation_is_proportional_with_a_floor"),
    (
        "sample",
        "hits += a + b",
        "hits += a",
        "test_sample.py::test_redact_masks_both_texts_and_counts_hits",
    ),
    (
        "calibrate",
        "sum(a != b for a, b in pairs)",
        "sum(a == b for a, b in pairs)",
        "test_calibrate.py::test_position_stats_by_hand",
    ),
    (
        "calibrate",
        "[rank * 3 // len(keys)]",
        "[rank * 3 // (len(keys) + 1)]",
        "test_calibrate.py::test_tertiles_by_rank",
    ),
    (
        "calibrate",
        'return gap("top") - gap("bottom")',
        'return gap("top")',
        "test_calibrate.py::test_length_bias_is_judge_minus_human_top_minus_bottom",
    ),
    (
        "calibrate",
        "judge_[i] - human[i]",
        "judge_[i]",
        "test_calibrate.py::test_length_bias_is_judge_minus_human_top_minus_bottom",
    ),
]

bad = [(m, o) for m, o, _, _ in M if Path(f"src/evals/{m}.py").read_text().count(o) != 1]
if bad:
    sys.exit(f"mutation targets not found exactly once: {bad}")
survived = 0
for mod, old, new, test in M:
    path = Path(f"src/evals/{mod}.py")
    src = path.read_text()
    path.write_text(src.replace(old, new))
    try:
        cmd = ["uv", "run", "pytest", "-q", "-x", f"tests/unit/evals/{test}"]
        # no bytecode: two same-size mutants written in one second would share a stale .pyc
        env = os.environ | {"PYTHONDONTWRITEBYTECODE": "1"}
        r = subprocess.run(cmd, capture_output=True, text=True, env=env)
    finally:
        path.write_text(src)
    verdict = "KILLED" if r.returncode != 0 else "SURVIVED"
    survived += verdict == "SURVIVED"
    print(f"{verdict} {mod}: {old.strip()!r} -> {new.strip()!r} [{test}]")
print(f"mutations {len(M)} survived {survived}")
sys.exit(1 if survived else 0)
