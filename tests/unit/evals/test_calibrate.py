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


def test_after_a_budget_stop_no_worker_takes_a_new_item():
    # 2 workers, 20 items. Item 0 is slow, so the caller waits on it while item 1 raises; the
    # other worker must stop there instead of running items 2..19.
    import time

    from evals.calibrate import run_all
    from evals.judge import BudgetExceeded

    ran = []

    def fn(i):
        ran.append(i)
        if i == 0:
            time.sleep(0.5)
        if i == 1:
            raise BudgetExceeded("cap")
        return i

    with pytest.raises(BudgetExceeded):
        run_all(fn, [(i,) for i in range(20)], 2)
    assert sorted(ran) == [0, 1]


def test_a_fingerprint_stop_is_raised_as_itself_when_an_earlier_call_sees_stop_set(monkeypatch):
    import threading
    import time
    from concurrent.futures import ThreadPoolExecutor

    from evals import calibrate
    from evals.judge import FingerprintMismatch

    raised = threading.Event()

    class FirstCallStartsAfterTheMismatch(ThreadPoolExecutor):
        first = True

        def submit(self, fn, *a):
            if not self.first:
                return super().submit(fn, *a)
            self.first = False

            def late(*b):
                raised.wait(5)
                time.sleep(0.1)
                return fn(*b)

            return super().submit(late, *a)

    def fn(i):
        if i == 1:
            raised.set()
            raise FingerprintMismatch("judge swapped")
        return i

    monkeypatch.setattr(calibrate, "ThreadPoolExecutor", FirstCallStartsAfterTheMismatch)
    with pytest.raises(FingerprintMismatch, match="judge swapped"):
        calibrate.run_all(fn, [(0,), (1,)], 2)


def test_pair_verdicts_are_logged_like_point_judgments(tmp_path):
    import json

    from test_judge import JV, FakeClient

    from evals.calibrate import calibrate
    from evals.judge import Budget

    pairs = [
        {"item_id": f"{i}{s}", "prompt": f"q{i}", "response": s} for i in range(100) for s in "xy"
    ]
    client = FakeClient(text=json.dumps({"rationale": "first is fuller", "better": "A"}))
    log = tmp_path / "log.jsonl"
    calibrate([], pairs, JV, {"judge": "s", "pair": "s"}, client, Budget(5), log, "s")
    lines = [json.loads(x) for x in log.read_text().splitlines()]
    assert len(lines) == 200 and {x["kind"] for x in lines} == {"pair"}
    assert all(x["verdict"] == {"better": "A"} for x in lines)
    assert all(x["rationale"] == "first is fuller" for x in lines)
    assert {x["item_id"].split(":")[1] for x in lines} == {"xy", "yx"}


def test_sensitivity_kappa_leaves_out_the_dropped_prompts():
    # kept a, b, c (d's prompt is dropped). Hand-derived Cohen's kappa:
    # answers_request judge TFT = human TFT: 1.0
    # correct judge FTT vs human TTF: p_o 1/3, p_e 2/3*2/3 + 1/3*1/3 = 5/9, (3/9-5/9)/(4/9) = -0.5
    # coherent judge TTF vs human TFF: p_o 2/3, p_e 2/3*1/3 + 1/3*2/3 = 4/9, (6/9-4/9)/(5/9) = 0.4
    from evals.calibrate import sensitivity

    def lab(i, p, a, c, co):
        return {"item_id": i, "prompt": p, "answers_request": a, "correct": c, "coherent": co}

    labels = [
        lab("a", "pa", True, True, True),
        lab("b", "pb", False, True, False),
        lab("c", "pc", True, False, False),
        lab("d", "pd", False, False, True),
    ]

    def call(i, a, c, co, model="M", rubric="r3", kind="point", label_set="s3"):
        v = {"answers_request": a, "correct": c, "coherent": co}
        return {"label_set": label_set, "rubric": rubric, "kind": kind, "item_id": i,
                "model": model, "verdict": v}  # fmt: skip

    calls = [
        call("a", True, False, True),
        call("b", False, True, True),
        call("c", True, True, False),
        call("d", True, True, False),  # dropped prompt
        call("a", False, False, False, rubric="r2"),  # another rubric
        call("a", False, False, False, label_set="s1"),  # another label set
        call("a", True, True, True, model="N"),
    ]
    got = sensitivity(calls, labels, {"pd"}, "r3", "s3")
    assert {k: v["n"] for k, v in got["M"].items()} == dict.fromkeys(got["M"], 3)
    assert got["M"]["answers_request"]["kappa"] == pytest.approx(1.0)
    assert got["M"]["correct"]["kappa"] == pytest.approx(-0.5)
    assert got["M"]["coherent"]["kappa"] == pytest.approx(0.4)
    assert got["N"]["correct"]["n"] == 1
