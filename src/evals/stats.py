"""Cohen's kappa (es-1) and a seeded percentile bootstrap CI (es-3, method 'percentile')."""

import math
import random
from collections.abc import Callable, Sequence


def kappa(a: Sequence[bool], b: Sequence[bool]) -> float:
    """(p_o - p_e) / (1 - p_e); nan when both raters use one label only (p_e = 1)."""
    n = len(a)
    if n == 0 or n != len(b):
        raise ValueError(f"kappa needs two equal, non-empty label lists, got {n} and {len(b)}")
    p_o = sum(x == y for x, y in zip(a, b, strict=True)) / n
    pa, pb = sum(a) / n, sum(b) / n
    p_e = pa * pb + (1 - pa) * (1 - pb)
    return math.nan if p_e == 1 else (p_o - p_e) / (1 - p_e)


def _quantile(xs: list[float], q: float) -> float:
    """Linear interpolation between order statistics (numpy's default)."""
    pos = q * (len(xs) - 1)
    lo = math.floor(pos)
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)


def bootstrap_ci(
    stat: Callable[..., float],
    cols: Sequence[Sequence],
    n_resamples: int = 9999,
    seed: int = 0,
    level: float = 0.95,
) -> tuple[float, float]:
    """Resample row indices with replacement (columns stay paired); percentile interval.

    Resamples where the statistic is undefined (nan) are dropped.
    """
    rng = random.Random(seed)
    n = len(cols[0])
    values = []
    for _ in range(n_resamples):
        ix = [rng.randrange(n) for _ in range(n)]
        v = stat(*([c[i] for i in ix] for c in cols))
        if not math.isnan(v):
            values.append(v)
    if not values:
        return math.nan, math.nan
    values.sort()
    tail = (1 - level) / 2
    return _quantile(values, tail), _quantile(values, 1 - tail)
