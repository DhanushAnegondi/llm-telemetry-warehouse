import json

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


def test_run_budget_holds_each_reservation_until_its_call_settles():
    # 8 concurrent generation calls each reserve 0.30 of a 1.00 cap; all checks happen before any
    # call settles. 3 fit (0.90), 5 are refused. Each settled call costs 500,000 Haiku output
    # tokens * 0.50 / MTok = 0.25, so spent = 0.75 and nothing stays reserved.
    import threading
    from concurrent.futures import ThreadPoolExecutor
    from decimal import Decimal

    from evals.gate import RunBudget
    from evals.judge import BudgetExceeded

    budget = RunBudget("1.00")
    all_checked = threading.Barrier(8)

    def call(_):
        try:
            budget.check(Decimal("0.30"))
        except BudgetExceeded:
            all_checked.wait()
            return "refused"
        all_checked.wait()
        budget.add({"input_tokens": 0, "output_tokens": 500_000})
        return "ran"

    with ThreadPoolExecutor(8) as pool:
        got = list(pool.map(call, range(8)))
    assert sorted(got) == ["ran"] * 3 + ["refused"] * 5
    assert (budget.spent, budget.reserved) == (Decimal("0.75"), Decimal(0))


def test_run_budget_release_frees_a_call_that_never_settled():
    from decimal import Decimal

    from evals.gate import RunBudget

    budget = RunBudget("1.00")
    budget.check(Decimal("0.60"))
    budget.release()  # the call raised before add
    budget.check(Decimal("0.60"))
    assert (budget.spent, budget.reserved) == (Decimal(0), Decimal("0.60"))


def test_turns_keep_the_prior_user_and_assistant_turns_in_order():
    from evals.gate import turns

    def m(role, *texts):
        return {"role": role, "parts": [{"type": "text", "content": t} for t in texts]}

    msgs = [
        m("system", "be brief"),
        m("user", "hi"),
        m("assistant", "hello", " there"),
        {"role": "assistant", "parts": [{"type": "tool_call", "name": "x"}]},
        m("user", "and now?"),
    ]
    assert turns(json.dumps(msgs)) == [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "hello there"},
        {"role": "user", "content": "and now?"},
    ]


def convo(*pairs):
    return json.dumps([{"role": r, "parts": [{"type": "text", "content": t}]} for r, t in pairs])


@pytest.mark.parametrize(
    ("pairs", "expected"),
    [
        (
            [("user", "q1"), ("assistant", "a1"), ("user", "")],
            [("user", "q1")],
        ),
        (
            [("assistant", "hi"), ("user", "q1"), ("assistant", "a1"), ("user", "q2")],
            [("user", "q1"), ("assistant", "a1"), ("user", "q2")],
        ),
        (
            [("user", "q1"), ("user", "q2"), ("assistant", "a1"), ("user", "q3")],
            [("user", "q1\n\nq2"), ("assistant", "a1"), ("user", "q3")],
        ),
        ([("assistant", "a1"), ("user", "")], []),
        ([("user", "q1"), ("assistant", "")], [("user", "q1")]),
    ],
    ids=["empty-last-user", "leading-assistant", "two-users-merged", "no-user-turn", "empty-tail"],
)
def test_turns_start_with_a_user_alternate_and_end_on_the_last_nonempty_user(pairs, expected):
    from evals.gate import turns

    assert [(t["role"], t["content"]) for t in turns(convo(*pairs))] == expected


def test_an_item_with_no_user_turn_is_counted_skipped_and_never_sent(capsys):
    from decimal import Decimal
    from types import SimpleNamespace

    from evals import Item
    from evals.gate import RunBudget, run_prompt

    class Conn:
        def execute(self, *a):
            pass

    class Client:
        @property
        def messages(self):
            raise AssertionError("a model call was made")

    items = [Item("x", b"", "s", "f", "m", "en", 0, convo(("assistant", "hi")), "{}")]
    with pytest.raises(RuntimeError, match="no item was judged"):
        run_prompt(
            Conn(),
            items,
            "d",
            1,
            "assistant-v1",
            SimpleNamespace(fingerprint="fp"),
            "sys",
            Client(),
            RunBudget(Decimal(1)),
            producer=None,
            log=None,
            workers=1,
        )
    assert "1 skipped" in capsys.readouterr().out
