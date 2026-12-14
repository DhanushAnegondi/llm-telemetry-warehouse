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
