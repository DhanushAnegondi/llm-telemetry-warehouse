import pytest

from evals.stats import bootstrap_ci, kappa


def table(tt: int, tf: int, ft: int, ff: int) -> tuple[list[bool], list[bool]]:
    """judge/human pairs: tt both true, tf judge true human false, ..."""
    pairs = [(1, 1)] * tt + [(1, 0)] * tf + [(0, 1)] * ft + [(0, 0)] * ff
    return [bool(j) for j, _ in pairs], [bool(h) for _, h in pairs]


def test_kappa_on_a_hand_made_2x2_table():
    # p_o = (20 + 15) / 50 = 0.7; judge true 25/50, human true 30/50
    # p_e = 0.5 * 0.6 + 0.5 * 0.4 = 0.5; kappa = (0.7 - 0.5) / (1 - 0.5) = 0.4
    judge, human = table(20, 5, 10, 15)
    assert kappa(judge, human) == pytest.approx(0.4)


def test_kappa_is_one_on_full_agreement_and_zero_at_chance():
    assert kappa([True, False, True], [True, False, True]) == pytest.approx(1.0)
    # p_o = 0.5, p_e = 0.5 * 0.5 + 0.5 * 0.5 = 0.5
    judge, human = table(1, 1, 1, 1)
    assert kappa(judge, human) == pytest.approx(0.0)


def mean(xs):
    return sum(xs) / len(xs)


def test_bootstrap_ci_is_deterministic_for_a_seed():
    data = [(i * 37) % 101 / 10 for i in range(50)]  # 50 distinct values: a near-continuous mean
    a = bootstrap_ci(mean, [data], n_resamples=2000, seed=7)
    b = bootstrap_ci(mean, [data], n_resamples=2000, seed=7)
    c = bootstrap_ci(mean, [data], n_resamples=2000, seed=8)
    assert a == b
    assert a != c


def test_bootstrap_percentile_ci_matches_the_normal_approximation():
    # mean of 50 ones and 50 zeros: se = sqrt(0.25 / 100) = 0.05
    # 95% ~ 0.5 -+ 0.098; a 90% CI would be 0.5 -+ 0.082 and fall outside the bounds
    lo, hi = bootstrap_ci(mean, [[1] * 50 + [0] * 50], n_resamples=9999, seed=1)
    assert 0.39 <= lo <= 0.41
    assert 0.59 <= hi <= 0.61


def test_bootstrap_resamples_columns_as_pairs():
    # diff is always exactly 1 when rows stay paired
    a, b = list(range(40)), [x + 1 for x in range(40)]
    lo, hi = bootstrap_ci(lambda x, y: mean(y) - mean(x), [a, b], n_resamples=500, seed=3)
    assert lo == pytest.approx(1.0) and hi == pytest.approx(1.0)
