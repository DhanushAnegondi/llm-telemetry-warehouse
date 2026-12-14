import ast
import math
import sys
from pathlib import Path

import pytest

import obskit
from obskit import (
    band,
    freshness,
    gap_count,
    gaps,
    lag,
    leak_hits,
    missing_values,
    null_rate,
    orphan_rate,
    payload_bytes,
    payload_oldest_days,
    vs_baseline,
)


def fields(r):
    return (r.check_id, r.subject, r.value, r.threshold, r.ok)


def test_freshness_300s_old_is_at_the_limit_and_ok():
    r = freshness("rc.clean", newest_ms=1_000_000, now_ms=1_300_000, max_age_s=300)
    assert fields(r) == ("freshness", "rc.clean", 300.0, 300.0, True)


def test_freshness_301s_old_breaches_and_the_message_names_it():
    r = freshness("rc.clean", newest_ms=1_000_000, now_ms=1_301_000, max_age_s=300)
    assert (r.value, r.ok) == (301.0, False)
    assert "rc.clean" in r.message and "301" in r.message


def test_freshness_with_no_record_is_infinitely_old():
    r = freshness("rc.clean", newest_ms=None, now_ms=1_000_000, max_age_s=300)
    assert math.isinf(r.value) and not r.ok


def test_null_rate_one_in_hundred_is_at_the_limit():
    assert fields(null_rate("user", nulls=1, total=100, max_pct=1.0)) == (
        "null_rate",
        "user",
        1.0,
        1.0,
        True,
    )


def test_null_rate_two_in_hundred_breaches():
    r = null_rate("user", nulls=2, total=100, max_pct=1.0)
    assert (r.value, r.ok) == (2.0, False)


def test_null_rate_of_no_rows_is_zero_and_ok():
    r = null_rate("user", nulls=0, total=0, max_pct=1.0)
    assert (r.value, r.ok) == (0.0, True)


def test_gaps_reports_the_hole_between_two_ranges():
    assert gaps([(0, 3), (5, 8)]) == [(3, 5)]


def test_gaps_sorts_and_merges_overlaps_before_looking_for_holes():
    assert gaps([(5, 8), (0, 3)]) == [(3, 5)]
    assert gaps([(0, 5), (3, 8), (10, 12)]) == [(8, 10)]
    assert gaps([(0, 10), (2, 3), (12, 13)]) == [(10, 12)]


def test_gaps_of_touching_ranges_or_nothing_is_empty():
    assert gaps([(0, 3), (3, 5)]) == []
    assert gaps([]) == []


def test_missing_values_counts_expected_but_unseen():
    r = missing_values("wikis", expected={"a", "b", "c"}, seen={"a", "c", "z"})
    assert fields(r) == ("missing_values", "wikis", 1.0, 0.0, False)


def test_missing_values_none_missing_is_ok_even_with_extras():
    assert missing_values("wikis", {"a"}, {"a", "z"}).ok


def test_gap_count_sums_the_missing_hours_of_every_hole():
    assert fields(gap_count("mart", [(0, 3), (5, 8), (10, 12)])) == (
        "gaps",
        "mart",
        4.0,
        0.0,
        False,
    )
    assert gap_count("mart", [(0, 3), (3, 5)]).ok


def test_orphan_rate_three_of_250_is_1_2_percent_and_pages_at_1_percent():
    r = orphan_rate("traffic", orphans=3, spans=250, max_pct=1.0)
    assert fields(r) == ("orphan_rate", "traffic", pytest.approx(1.2), 1.0, False)
    assert "1.2" in r.message and "traffic" in r.message


def test_orphan_rate_at_exactly_the_limit_is_ok_and_above_a_tenth_warns():
    assert orphan_rate("traffic", orphans=5, spans=500, max_pct=1.0).ok
    assert not orphan_rate("traffic", orphans=2, spans=250, max_pct=0.1).ok
    assert orphan_rate("traffic", orphans=2, spans=250, max_pct=1.0).ok


def test_orphan_rate_of_no_spans_is_zero_and_ok():
    r = orphan_rate("traffic", orphans=0, spans=0, max_pct=1.0)
    assert (r.value, r.ok) == (0.0, True)


def test_cost_130_against_baseline_mean_100_is_plus_30_and_the_boundary_is_ok():
    r = vs_baseline("cost_vs_baseline", "chat", 130.0, [90.0, 100.0, 110.0], 30.0)
    assert fields(r) == ("cost_vs_baseline", "chat", 30.0, 30.0, True)


def test_float_costs_at_exactly_plus_30_percent_are_ok():
    assert vs_baseline("cost_vs_baseline", "chat", 1.3, [1.0, 1.0, 1.0], 30.0).ok
    assert vs_baseline("cost_vs_baseline", "chat", 0.26, [0.1, 0.2, 0.3], 30.0).ok
    assert not vs_baseline("cost_vs_baseline", "chat", 1.3001, [1.0, 1.0, 1.0], 30.0).ok


def test_cost_above_plus_30_percent_is_not_ok():
    r = vs_baseline("cost_vs_baseline", "chat", 131.0, [90.0, 100.0, 110.0], 30.0)
    assert fields(r) == ("cost_vs_baseline", "chat", pytest.approx(31.0), 30.0, False)
    assert "131" in r.message and "100" in r.message


def test_cost_below_baseline_is_ok_with_a_negative_change():
    r = vs_baseline("cost_vs_baseline", "chat", 50.0, [100.0], 30.0)
    assert (r.value, r.ok) == (-50.0, True)


def test_no_baseline_or_a_zero_baseline_cannot_alert():
    assert vs_baseline("cost_vs_baseline", "chat", 5.0, [], 30.0).ok
    assert vs_baseline("cost_vs_baseline", "chat", 5.0, [0.0, 0.0], 30.0).ok


def test_output_tokens_p95_300_against_200_is_1_5x_and_ok_301_is_not():
    assert vs_baseline("output_tokens_p95", "v3", 300.0, [200.0], 50.0).ok
    r = vs_baseline("output_tokens_p95", "v3", 301.0, [200.0], 50.0)
    assert (r.check_id, r.ok) == ("output_tokens_p95", False)


HISTORY = [(30, 40), (40, 60)]


def test_band_of_70_in_100_is_wilson_0_6041_to_0_7811():
    r = band("fp1/item1", passes=60, total=100, history=HISTORY)
    assert r.check_id == "judge_pass_band"
    assert (r.value, r.threshold) == (pytest.approx(0.60), pytest.approx(0.60415, abs=1e-4))
    assert not r.ok


def test_band_day_just_inside_either_edge_is_ok():
    assert band("fp1/item1", 61, 100, HISTORY).ok
    assert band("fp1/item1", 78, 100, HISTORY).ok


def test_band_day_above_the_upper_edge_is_not_ok_and_reports_that_edge():
    r = band("fp1/item1", 79, 100, HISTORY)
    assert not r.ok
    assert r.threshold == pytest.approx(0.78105, abs=1e-4)


def test_band_without_history_or_a_day_without_judgments_cannot_alert():
    assert band("fp1/item1", 10, 100, []).ok
    assert band("fp1/item1", 0, 0, HISTORY).ok


def test_lag_with_no_backlog_is_zero_however_old_the_last_commit():
    r = lag("otlp_spans", backlog=0, last_commit_age_s=10_000.0, max_s=300.0)
    assert (r.check_id, r.value, r.ok) == ("stream_lag_s", 0.0, True)


def test_lag_with_backlog_uses_the_age_of_the_last_commit():
    assert lag("otlp_spans", 5, 300.0, 300.0).ok
    r = lag("otlp_spans", 5, 301.0, 300.0)
    assert (r.value, r.ok) == (301.0, False)


def test_lag_with_backlog_and_no_commit_ever_is_infinite():
    r = lag("otlp_spans", 5, None, 300.0)
    assert math.isinf(r.value) and not r.ok


def test_leak_hits_zero_is_ok_one_is_not():
    assert leak_hits("payloads", 0).ok
    r = leak_hits("payloads", 1)
    assert (r.check_id, r.value, r.threshold, r.ok) == ("pii_leak_hits", 1.0, 0.0, False)


def test_payload_bytes_at_the_cap_is_ok_one_over_is_not():
    assert payload_bytes("store", 1_000, 1_000).ok
    r = payload_bytes("store", 1_001, 1_000)
    assert (r.check_id, r.ok) == ("payload_bytes", False)


def test_payload_oldest_days_21_ok_22_not_empty_store_ok():
    assert payload_oldest_days("store", 21.0, 21.0).ok
    r = payload_oldest_days("store", 22.0, 21.0)
    assert (r.check_id, r.ok) == ("payload_oldest_days", False)
    assert payload_oldest_days("store", None, 21.0).ok


def test_obskit_imports_only_stdlib_psycopg_and_itself():
    allowed = set(sys.stdlib_module_names) | {"psycopg", "obskit"}
    found = set()
    for path in Path(obskit.__file__).parent.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Import):
                found |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                found.add(node.module.split(".")[0])
    assert found <= allowed, found - allowed
