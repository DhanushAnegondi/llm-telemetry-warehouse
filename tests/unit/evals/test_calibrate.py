import pytest

from evals.calibrate import length_bias, position_stats, tertiles


def test_position_stats_by_hand():
    # pairs 1, 3, 4 pick the same response in both orders; verdicts A,B,A,A,B,A,B,A: 5 of 8 A
    consistency, first_win = position_stats([("A", "B"), ("A", "A"), ("B", "A"), ("B", "A")])
    assert consistency == 0.75 and first_win == 0.625


def test_tertiles_by_rank():
    assert tertiles([5, 1, 3, 2, 6, 4]) == ["top", "bottom", "mid", "bottom", "top", "mid"]


def test_length_bias_is_judge_minus_human_top_minus_bottom():
    # top: judge 2/2 vs human 0/2 -> +1.0; bottom: judge 1/2 vs human 2/2 -> -0.5; bias 1.5
    t = ["top", "top", "bottom", "bottom", "mid", "mid"]
    judge = [True, True, True, False, True, False]
    human = [False, False, True, True, False, False]
    assert length_bias(t, judge, human) == pytest.approx(1.5)


def _run(client, tmp_path):
    from test_judge import JV

    from evals.calibrate import calibrate
    from evals.judge import Budget

    rows = [
        {"item_id": f"i{n}", "prompt": "p", "response": "r" * n, "verbosity": n} for n in range(3)
    ]
    labels = [r | dict.fromkeys(("answers_request", "correct", "coherent"), True) for r in rows]
    pairs = [{"prompt": "q", "response": "a"}, {"prompt": "q", "response": "b"}]
    systems = {"judge": "s", "pair": "s"}
    return calibrate(labels, pairs, JV, systems, client, Budget(1), tmp_path / "log.jsonl", "s")


def test_a_swapped_judge_model_stops_the_calibration(tmp_path):
    from test_judge import FakeClient

    from evals.judge import FingerprintMismatch

    with pytest.raises(FingerprintMismatch):
        _run(FakeClient(model="claude-sonnet-5"), tmp_path)


def test_a_judge_that_always_fails_raises_instead_of_reporting(tmp_path):
    from test_judge import FakeClient

    with pytest.raises(RuntimeError, match="every judge call failed"):
        _run(FakeClient(stop="max_tokens"), tmp_path)


def test_a_pairs_only_run_measures_position_bias_and_judges_no_item(tmp_path):
    import json

    from test_judge import JV, FakeClient

    from evals.calibrate import calibrate
    from evals.judge import Budget

    # 100 prompts x 2 responses; the fake always answers "A": every pair flips with the order
    pairs = [{"prompt": f"q{i}", "response": f"r{i}{s}"} for i in range(100) for s in "xy"]
    client = FakeClient(text=json.dumps({"rationale": "r", "better": "A"}))
    systems = {"judge": "s", "pair": "s"}
    r = calibrate([], pairs, JV, systems, client, Budget(5), tmp_path / "log.jsonl", "s")
    assert r["items"] == {} and len(client.requests) == 200
    assert (r["position"]["consistency"], r["position"]["first_position_win_rate"]) == (0, 1)
