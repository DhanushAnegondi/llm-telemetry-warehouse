import math
from collections.abc import Sequence
from dataclasses import dataclass

FLOAT_SLACK_PCT = 1e-9
WILSON_Z_95 = 1.96


@dataclass(frozen=True, slots=True)
class Result:
    check_id: str
    subject: str
    value: float
    threshold: float
    ok: bool
    message: str


def _within(check_id: str, subject: str, value: float, threshold: float) -> Result:
    ok = value <= threshold
    verdict = "within" if ok else "above"
    message = f"{check_id} {subject}: {value:g} {verdict} {threshold:g}"
    return Result(check_id, subject, value, threshold, ok, message)


def _pct(part: int, whole: int) -> float:
    return 100.0 * part / whole if whole else 0.0


def freshness(subject: str, newest_ms: int | None, now_ms: int, max_age_s: int) -> Result:
    age_s = float("inf") if newest_ms is None else (now_ms - newest_ms) / 1000
    return _within("freshness", subject, age_s, max_age_s)


def null_rate(subject: str, nulls: int, total: int, max_pct: float) -> Result:
    return _within("null_rate", subject, _pct(nulls, total), max_pct)


def gaps(ranges: Sequence[tuple[int, int]]) -> list[tuple[int, int]]:
    holes: list[tuple[int, int]] = []
    covered_to: int | None = None
    for start, end in sorted(ranges):
        if covered_to is not None and start > covered_to:
            holes.append((covered_to, start))
        covered_to = end if covered_to is None else max(covered_to, end)
    return holes


def missing_values(subject: str, expected: set[str], seen: set[str]) -> Result:
    return _within("missing_values", subject, float(len(expected - seen)), 0.0)


def gap_count(subject: str, ranges: Sequence[tuple[int, int]]) -> Result:
    missing = sum(end - start for start, end in gaps(ranges))
    return _within("gaps", subject, float(missing), 0.0)


def orphan_rate(subject: str, orphans: int, spans: int, max_pct: float) -> Result:
    return _within("orphan_rate", subject, _pct(orphans, spans), max_pct)


def vs_baseline(
    check_id: str, subject: str, value: float, baseline: Sequence[float], max_increase_pct: float
) -> Result:
    mean = sum(baseline) / len(baseline) if baseline else 0.0
    if mean <= 0:
        message = f"{check_id} {subject}: no baseline to compare {value:g}"
        return Result(check_id, subject, 0.0, max_increase_pct, True, message)
    change_pct = (value - mean) * 100 / mean
    ok = change_pct <= max_increase_pct + FLOAT_SLACK_PCT
    message = (
        f"{check_id} {subject}: {value:g} is {change_pct:+.1f}% against baseline mean {mean:g}"
        f" (limit +{max_increase_pct:g}%)"
    )
    return Result(check_id, subject, change_pct, max_increase_pct, ok, message)


def _wilson(passes: int, total: int) -> tuple[float, float]:
    z = WILSON_Z_95
    p = passes / total
    denom = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denom
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denom
    return centre - half, centre + half


def band(subject: str, passes: int, total: int, history: Sequence[tuple[int, int]]) -> Result:
    check_id = "judge_pass_band"
    past_total = sum(t for _, t in history)
    if past_total == 0 or total == 0:
        return Result(check_id, subject, 0.0, 0.0, True, f"{check_id} {subject}: no band yet")
    low, high = _wilson(sum(p for p, _ in history), past_total)
    rate = passes / total
    ok = low <= rate <= high
    edge = low if rate < (low + high) / 2 else high
    verdict = "inside" if ok else "outside"
    message = f"{check_id} {subject}: pass rate {rate:.3f} {verdict} [{low:.3f}, {high:.3f}]"
    return Result(check_id, subject, rate, edge, ok, message)


def lag(subject: str, backlog: int, last_commit_age_s: float | None, max_s: float) -> Result:
    if backlog <= 0:
        age_s = 0.0
    else:
        age_s = math.inf if last_commit_age_s is None else last_commit_age_s
    return _within("stream_lag_s", subject, age_s, max_s)


def leak_hits(subject: str, hits: int) -> Result:
    return _within("pii_leak_hits", subject, float(hits), 0.0)


def payload_bytes(subject: str, total_bytes: int, max_bytes: int) -> Result:
    return _within("payload_bytes", subject, float(total_bytes), float(max_bytes))


def payload_oldest_days(subject: str, oldest_days: float | None, max_days: float) -> Result:
    return _within("payload_oldest_days", subject, oldest_days or 0.0, max_days)
