import pytest

from evals.gate import Run, gate
from evals.judge import FingerprintMismatch

FP = "f" * 64
ITEMS = ("answers_request", "correct", "coherent")
KAPPA = {"answers_request": 0.75, "correct": 0.5, "coherent": 0.2}


def run(passes: list[bool], fp=FP, status="done", run_id="r") -> Run:
    js = {f"i{n}": {k: p for k in ITEMS} for n, p in enumerate(passes)}
    return Run(run_id, "wildchat-en", 1, f"prompt-{run_id}", fp, status, js)


BASE = run([True] * 180 + [False] * 20, run_id="base")


def test_planted_regression_fails():
    # v2 loses 30 of the 180 passes: delta = -30/200 = -0.15
    cand = run([True] * 150 + [False] * 50, run_id="cand")
    res = gate(BASE, cand, FP, KAPPA)
    assert res["verdict"] == "fail"
    item = res["items"]["answers_request"]
    assert item["gated"] and item["delta"] == pytest.approx(-0.15) and item["ci"][1] < 0
    assert not res["items"]["correct"]["gated"]


def test_no_op_candidate_passes():
    res = gate(BASE, run([True] * 180 + [False] * 20, run_id="cand"), FP, KAPPA)
    assert res["verdict"] == "pass"
    assert res["items"]["answers_request"]["delta"] == 0


def test_small_drop_with_ci_below_zero_passes_on_the_delta_rule():
    # delta = -4/200 = -0.02 > -0.03, though every paired resample is <= 0
    cand = run([True] * 176 + [False] * 24, run_id="cand")
    res = gate(BASE, cand, FP, KAPPA)
    assert res["items"]["answers_request"]["ci"][1] < 0
    assert res["verdict"] == "pass"


def test_regression_on_an_ungated_item_does_not_fail():
    cand = run([True] * 180 + [False] * 20, run_id="cand")
    for n in range(100):
        cand.judgments[f"i{n}"]["correct"] = False
    assert gate(BASE, cand, FP, KAPPA)["verdict"] == "pass"


def test_no_gated_item_fails_closed():
    res = gate(BASE, run([True] * 180 + [False] * 20), FP, dict.fromkeys(ITEMS, 0.69))
    assert res["verdict"] == "fail"


def test_scores_from_another_fingerprint_are_refused():
    with pytest.raises(FingerprintMismatch):
        gate(BASE, run([True] * 200, fp="e" * 64), FP, KAPPA)
    with pytest.raises(FingerprintMismatch):
        gate(BASE, run([True] * 200), "e" * 64, KAPPA)


def test_a_baseline_that_is_not_done_is_refused():
    with pytest.raises(ValueError, match="done"):
        gate(run([True] * 200, status="running"), run([True] * 200), FP, KAPPA)
