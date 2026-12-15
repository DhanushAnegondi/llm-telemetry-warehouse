from datetime import UTC, date, datetime, timedelta

import pytest

from telemetry.monitor import SEVERITIES, Broker, Finding, Inputs, evaluate, plan

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
DAY = date(2026, 12, 13)


def broker(tail=0, unroutable=0, exists=True) -> Broker:
    return Broker(exists, tail, unroutable)


def make_inputs(**kw) -> Inputs:
    base = dict(
        orphans=[],
        cost=[],
        output_p95=[],
        judge=[],
        committed_next=0,
        last_commit_at=NOW,
        counters={},
        close_lag_p95_s=[],
        modeler_pass_p95_s=1.0,
        payload_oldest=None,
        broker=broker(),
        prev_broker=broker(),
    )
    return Inputs(**{**base, **kw})


def shape(findings: list[Finding]):
    return [
        (
            f.result.check_id,
            f.result.subject,
            round(f.result.value, 6),
            f.result.threshold,
            f.result.ok,
            f.severity,
            f.owner,
        )
        for f in findings
    ]


def pick(findings: list[Finding], check_id: str) -> Finding:
    return next(f for f in findings if f.result.check_id == check_id)


def hand_made() -> Inputs:
    prior = [("chat", DAY - timedelta(days=n), 10.0, False) for n in range(1, 8)]
    return make_inputs(
        orphans=[("assistant", 30, 10000), ("other", 200, 10000), ("traffic", 5, 10000)],
        cost=[*prior, ("chat", DAY, 14.0, True), ("embed", DAY, 5.0, True)],
        output_p95=[("v1", DAY, 140.0, 100.0)],
        judge=[("abc123/correct", DAY, (18, 20), True)],
        committed_next=900,
        last_commit_at=NOW - timedelta(seconds=400),
        counters={"lander_pii_hits": 2.0},
        close_lag_p95_s=[("assistant", 700.0), ("traffic", 40.0)],
        modeler_pass_p95_s=12.0,
        payload_oldest=NOW - timedelta(days=25),
        broker=broker(tail=1000, unroutable=3),
        prev_broker=broker(tail=1000, unroutable=3),
    )


def test_one_iteration_gives_the_exact_results():
    assert shape(evaluate(hand_made(), NOW)) == [
        ("orphan_span_rate", "assistant", 0.3, 0.1, False, "warn", "modeler"),
        ("orphan_span_rate", "other", 2.0, 1.0, False, "page", "modeler"),
        ("orphan_span_rate", "traffic", 0.05, 0.1, True, "warn", "modeler"),
        ("cost_vs_baseline", "chat", 40.0, 30, False, "warn", "modeler"),
        ("cost_vs_baseline", "embed", 0.0, 30, True, "warn", "modeler"),
        ("output_tokens_p95", "v1", 40.0, 50, True, "warn", "modeler"),
        ("judge_pass_band", "abc123/correct", 0.0, 0.0, True, "warn", "evals"),
        ("stream_missing", "otlp_spans", 0.0, 0.0, True, "page", "broker"),
        ("stream_lag_s", "otlp_spans", 400.0, 300, False, "page", "lander"),
        ("unroutable", "otlp_spans", 0.0, 0.0, True, "page", "broker"),
        ("attr_type_errors", "ops.metric", 0.0, 0.0, True, "warn", "lander"),
        ("content_not_json", "ops.metric", 0.0, 0.0, True, "warn", "lander"),
        ("span_conflicts", "ops.metric", 0.0, 0.0, True, "warn", "modeler"),
        ("calls_without_usage", "ops.metric", 0.0, 0.0, True, "warn", "modeler"),
        ("bad_usage_calls", "ops.metric", 0.0, 0.0, True, "warn", "modeler"),
        ("pii_leak_hits", "lander", 2.0, 0.0, False, "page", "collector"),
        ("trace_close_lag_p95_s", "assistant", 700.0, 600, False, "warn", "modeler"),
        ("trace_close_lag_p95_s", "traffic", 40.0, 600, True, "warn", "modeler"),
        ("modeler_pass_s", "ops.metric", 12.0, 30, True, "warn", "modeler"),
        ("payload_oldest_days", "payloads", 25.0, 21, False, "warn", "lander"),
    ]


def test_alerts_are_the_failures_and_the_missing_baselines():
    findings = evaluate(hand_made(), NOW)
    alerts, resolved = plan(findings)
    assert [(a.check_id, a.subject, a.severity, a.dedup_key) for a in alerts] == [
        ("orphan_span_rate", "assistant", "warn", "orphan_span_rate:assistant:warn"),
        ("orphan_span_rate", "other", "page", "orphan_span_rate:other:page"),
        ("cost_vs_baseline", "chat", "warn", "cost_vs_baseline:chat:warn"),
        ("cost_vs_baseline", "embed", "info", "cost_vs_baseline:embed:info"),
        ("judge_pass_band", "abc123/correct", "info", "judge_pass_band:abc123/correct:info"),
        ("stream_lag_s", "otlp_spans", "page", "stream_lag_s:otlp_spans:page"),
        ("pii_leak_hits", "lander", "page", "pii_leak_hits:lander:page"),
        ("trace_close_lag_p95_s", "assistant", "warn", "trace_close_lag_p95_s:assistant:warn"),
        ("payload_oldest_days", "payloads", "warn", "payload_oldest_days:payloads:warn"),
    ]
    assert alerts[1].owner == "modeler"
    assert "no baseline" in alerts[3].message
    assert len(resolved) == len(findings) * len(SEVERITIES) - len(alerts)
    assert "orphan_span_rate:other:warn" in resolved
    assert "orphan_span_rate:other:info" in resolved
    assert "orphan_span_rate:assistant:page" in resolved
    assert "orphan_span_rate:other:page" not in resolved


def cost_rows(latest_day: date, latest_value: float):
    prior = [("chat", latest_day - timedelta(days=n), 10.0, False) for n in range(1, 8)]
    return [*prior, ("chat", latest_day, latest_value, True)]


def test_a_new_day_keeps_the_subject_so_the_day_one_alert_ends_resolved():
    fires = evaluate(make_inputs(cost=cost_rows(date(2026, 3, 5), 14.0)), NOW)
    clears = evaluate(make_inputs(cost=cost_rows(date(2026, 3, 6), 10.0)), NOW)
    alerts, _ = plan([pick(fires, "cost_vs_baseline")])
    assert [a.dedup_key for a in alerts] == ["cost_vs_baseline:chat:warn"]
    assert "2026-03-05" in alerts[0].message
    alerts, resolved = plan([pick(clears, "cost_vs_baseline")])
    assert alerts == []
    assert "cost_vs_baseline:chat:warn" in resolved


def test_an_open_alert_whose_finding_is_gone_is_resolved():
    open_keys = {"cost_vs_baseline:gone:warn", "orphan_span_rate:traffic:page"}
    findings = evaluate(make_inputs(orphans=[("traffic", 200, 10000)]), NOW)
    _, resolved = plan(findings, open_keys)
    assert "cost_vs_baseline:gone:warn" in resolved
    assert resolved.count("orphan_span_rate:traffic:page") == 0


def test_output_p95_above_one_and_a_half_times_the_prior_p95_breaches():
    out = evaluate(make_inputs(output_p95=[("v1", DAY, 160.0, 100.0)]), NOW)
    f = pick(out, "output_tokens_p95")
    assert (f.result.value, f.result.threshold, f.result.ok, f.severity) == (
        60.0,
        50,
        False,
        "warn",
    )


def test_output_p95_without_prior_days_says_no_baseline():
    out = evaluate(make_inputs(output_p95=[("v1", DAY, 160.0, None)]), NOW)
    assert "no baseline" in pick(out, "output_tokens_p95").result.message


def test_judge_pass_rate_outside_the_wilson_band_breaches():
    rows = [
        ("abc/correct", DAY, (2, 20), True),
        ("abc/correct", DAY - timedelta(days=1), (18, 20), False),
        ("abc/correct", DAY - timedelta(days=2), (18, 20), False),
    ]
    f = pick(evaluate(make_inputs(judge=rows), NOW), "judge_pass_band")
    assert (f.result.ok, f.result.value, f.severity) == (False, 0.1, "warn")
    assert f.result.threshold == pytest.approx(0.7695, abs=1e-3)


def test_no_modeler_pass_in_the_window_is_a_breach_not_a_quiet_zero():
    f = pick(evaluate(make_inputs(modeler_pass_p95_s=None), NOW), "modeler_pass_s")
    assert (f.result.ok, f.severity) == (False, "warn")
    assert "no pass in window" in f.result.message


def test_missing_stream_pages_and_skips_the_stream_checks():
    out = evaluate(make_inputs(broker=broker(exists=False)), NOW)
    stream = [
        (f.result.check_id, f.result.ok) for f in out if f.result.check_id.startswith("stream")
    ]
    assert stream == [("stream_missing", False)]
    assert "unroutable" not in {f.result.check_id for f in out}


def test_unreachable_broker_pages_instead_of_going_quiet():
    out = evaluate(make_inputs(broker=None), NOW)
    found = [(f.result.check_id, f.result.ok, f.severity) for f in out if f.owner == "broker"]
    assert found == [("broker_unreachable", False, "page")]


def test_first_iteration_has_no_broker_baseline_and_says_so():
    out = evaluate(make_inputs(prev_broker=None), NOW)
    rises = [f for f in out if f.result.check_id == "unroutable"]
    assert [(f.result.check_id, f.result.ok) for f in rises] == [("unroutable", True)]
    assert "no baseline" in rises[0].result.message
    alerts, _ = plan(rises)
    assert [a.severity for a in alerts] == ["info"]


def test_a_stream_that_stops_growing_while_publishing_raises_no_second_page():
    inputs = make_inputs(
        committed_next=1000, broker=broker(tail=1000, unroutable=5), prev_broker=broker(tail=1000)
    )
    pages = [f for f in evaluate(inputs, NOW) if not f.result.ok and f.severity == "page"]
    assert [f.result.check_id for f in pages] == ["unroutable"]


def test_unroutable_rise_pages_and_a_broker_restart_does_not():
    rising = make_inputs(broker=broker(5, 4), prev_broker=broker(5, 1))
    reset = make_inputs(broker=broker(5, 0), prev_broker=broker(5, 7))
    got = [
        [
            (f.result.value, f.result.ok)
            for f in evaluate(i, NOW)
            if f.result.check_id == "unroutable"
        ]
        for i in (rising, reset)
    ]
    assert got == [[(3.0, False)], [(0.0, True)]]


def test_escalation_from_warn_to_page_resolves_the_warn_key():
    warn = evaluate(make_inputs(orphans=[("traffic", 20, 10000)]), NOW)
    page = evaluate(make_inputs(orphans=[("traffic", 200, 10000)]), NOW)
    assert [a.dedup_key for a in plan(warn)[0]] == ["orphan_span_rate:traffic:warn"]
    alerts, resolved = plan(page)
    assert [a.dedup_key for a in alerts] == ["orphan_span_rate:traffic:page"]
    assert "orphan_span_rate:traffic:warn" in resolved


def lag_alerts(**kw):
    f = pick(evaluate(make_inputs(**kw), NOW), "stream_lag_s")
    return f, plan([f])[0]


def test_before_the_first_commit_the_lag_is_info_not_a_page():
    f, alerts = lag_alerts(
        last_commit_at=None, broker=broker(tail=500), prev_broker=broker(tail=500)
    )
    assert "no commit yet" in f.result.message
    assert [a.severity for a in alerts] == ["info"]


def test_a_commit_older_than_the_limit_pages_while_the_stream_has_grown():
    old = NOW - timedelta(seconds=400)
    _, alerts = lag_alerts(committed_next=10, last_commit_at=old, broker=broker(tail=500))
    assert [a.severity for a in alerts] == ["page"]
    _, alerts = lag_alerts(committed_next=500, last_commit_at=old, broker=broker(tail=500))
    assert alerts == []


def test_a_bad_usage_call_in_the_window_warns_the_modeler_owner():
    findings = evaluate(make_inputs(counters={"bad_usage_calls": 3.0}), NOW)
    assert shape([pick(findings, "bad_usage_calls")]) == [
        ("bad_usage_calls", "ops.metric", 3.0, 0.0, False, "warn", "modeler")
    ]
    alerts, _ = plan(findings)
    assert [(a.check_id, a.severity, a.owner) for a in alerts] == [
        ("bad_usage_calls", "warn", "modeler")
    ]
