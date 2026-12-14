from datetime import UTC, date, datetime, timedelta

from telemetry.monitor import Broker, Finding, Inputs, evaluate, plan

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
DAY = date(2026, 12, 13)


def make_inputs(**kw) -> Inputs:
    base = dict(
        orphans=[],
        cost=[],
        output_p95=[],
        judge=[],
        committed_next=0,
        last_commit_at=None,
        counters={},
        close_lag_p95_s=None,
        modeler_pass_p95_s=None,
        payload_oldest=None,
        broker=Broker(True, 0, 0, 0),
        prev_broker=Broker(True, 0, 0, 0),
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


def hand_made() -> Inputs:
    prior = [("chat", DAY - timedelta(days=n), 10.0, False) for n in range(1, 8)]
    return make_inputs(
        orphans=[("assistant", 30, 10000), ("other", 200, 10000), ("traffic", 5, 10000)],
        cost=[*prior, ("chat", DAY, 14.0, True), ("embed", DAY, 5.0, True)],
        output_p95=[
            ("v1", DAY - timedelta(days=2), 100.0, False),
            ("v1", DAY - timedelta(days=1), 100.0, False),
            ("v1", DAY, 140.0, True),
        ],
        judge=[("abc123/correct", DAY, (18, 20), True)],
        committed_next=900,
        last_commit_at=NOW - timedelta(seconds=400),
        counters={"lander_pii_hits": 2.0},
        close_lag_p95_s=700.0,
        modeler_pass_p95_s=12.0,
        payload_oldest=NOW - timedelta(days=25),
        broker=Broker(True, 1000, 5000, 3),
        prev_broker=Broker(True, 1000, 4980, 3),
    )


def test_one_iteration_gives_the_exact_results():
    assert shape(evaluate(hand_made(), NOW)) == [
        ("orphan_rate", "assistant", 0.3, 0.1, False, "warn", "modeler"),
        ("orphan_rate", "other", 2.0, 1.0, False, "page", "modeler"),
        ("orphan_rate", "traffic", 0.05, 0.1, True, "warn", "modeler"),
        ("cost_vs_baseline", "chat@2026-12-13", 40.0, 30, False, "warn", "modeler"),
        ("cost_vs_baseline", "embed@2026-12-13", 0.0, 30, True, "warn", "modeler"),
        ("output_tokens_p95", "v1@2026-12-13", 40.0, 50, True, "warn", "modeler"),
        ("judge_pass_band", "abc123/correct@2026-12-13", 0.0, 0.0, True, "warn", "evals"),
        ("stream_missing", "otlp_spans", 0.0, 0.0, True, "page", "broker"),
        ("stream_lag_s", "otlp_spans", 400.0, 300, False, "page", "lander"),
        ("unroutable", "otlp_spans", 0.0, 0.0, True, "page", "broker"),
        ("stream_silent", "otlp_spans", 20.0, 0.0, False, "page", "broker"),
        ("lander_pii_hits", "ops.metric", 2.0, 0.0, False, "page", "collector"),
        ("attr_type_errors", "ops.metric", 0.0, 0.0, True, "warn", "lander"),
        ("content_not_json", "ops.metric", 0.0, 0.0, True, "warn", "lander"),
        ("span_conflicts", "ops.metric", 0.0, 0.0, True, "warn", "modeler"),
        ("calls_without_usage", "ops.metric", 0.0, 0.0, True, "warn", "modeler"),
        ("trace_close_lag_p95_s", "mart.trace", 700.0, 600, False, "warn", "modeler"),
        ("modeler_pass_s", "ops.metric", 12.0, 30, True, "warn", "modeler"),
        ("payload_oldest_days", "payloads", 25.0, 21, False, "warn", "lander"),
    ]


def test_alerts_are_the_failures_and_the_missing_baselines():
    alerts, resolved = plan(evaluate(hand_made(), NOW))
    assert [(a.check_id, a.subject, a.severity, a.dedup_key) for a in alerts] == [
        ("orphan_rate", "assistant", "warn", "orphan_rate:assistant:warn"),
        ("orphan_rate", "other", "page", "orphan_rate:other:page"),
        ("cost_vs_baseline", "chat@2026-12-13", "warn", "cost_vs_baseline:chat@2026-12-13:warn"),
        ("cost_vs_baseline", "embed@2026-12-13", "info", "cost_vs_baseline:embed@2026-12-13:info"),
        (
            "judge_pass_band",
            "abc123/correct@2026-12-13",
            "info",
            "judge_pass_band:abc123/correct@2026-12-13:info",
        ),
        ("stream_lag_s", "otlp_spans", "page", "stream_lag_s:otlp_spans:page"),
        ("stream_silent", "otlp_spans", "page", "stream_silent:otlp_spans:page"),
        ("lander_pii_hits", "ops.metric", "page", "lander_pii_hits:ops.metric:page"),
        ("trace_close_lag_p95_s", "mart.trace", "warn", "trace_close_lag_p95_s:mart.trace:warn"),
        ("payload_oldest_days", "payloads", "warn", "payload_oldest_days:payloads:warn"),
    ]
    assert alerts[1].owner == "modeler"
    assert "no baseline" in alerts[3].message
    assert len(resolved) == 47
    assert "orphan_rate:other:warn" in resolved
    assert "orphan_rate:other:info" in resolved
    assert "orphan_rate:assistant:page" in resolved
    assert "orphan_rate:other:page" not in resolved
    assert (
        "stream_missing:otlp_spans:page" not in resolved
        or "stream_missing:otlp_spans:warn" in resolved
    )
    assert "stream_missing:otlp_spans:page" in resolved


def test_missing_stream_pages_and_skips_the_stream_checks():
    out = evaluate(make_inputs(broker=Broker(False, 0, 0, 0)), NOW)
    stream = [
        (f.result.check_id, f.result.ok) for f in out if f.result.check_id.startswith("stream")
    ]
    assert stream == [("stream_missing", False)]
    assert "unroutable" not in {f.result.check_id for f in out}


def test_unreachable_broker_pages_instead_of_going_quiet():
    out = evaluate(make_inputs(broker=None), NOW)
    broker = [(f.result.check_id, f.result.ok, f.severity) for f in out if f.owner == "broker"]
    assert broker == [("broker_unreachable", False, "page")]


def test_first_iteration_has_no_broker_baseline_and_says_so():
    out = evaluate(make_inputs(prev_broker=None), NOW)
    rises = [f for f in out if f.result.check_id in {"unroutable", "stream_silent"}]
    assert [(f.result.check_id, f.result.ok) for f in rises] == [
        ("unroutable", True),
        ("stream_silent", True),
    ]
    assert all("no baseline" in f.result.message for f in rises)
    alerts, _ = plan(rises)
    assert [a.severity for a in alerts] == ["info", "info"]


def test_published_with_a_growing_stream_is_not_silent():
    inputs = make_inputs(
        broker=Broker(True, 1020, 5000, 0), prev_broker=Broker(True, 1000, 4980, 0)
    )
    silent = [f for f in evaluate(inputs, NOW) if f.result.check_id == "stream_silent"]
    assert [(f.result.value, f.result.ok) for f in silent] == [(0.0, True)]


def test_unroutable_rise_pages_and_a_broker_restart_does_not():
    rising = make_inputs(broker=Broker(True, 5, 9, 4), prev_broker=Broker(True, 5, 9, 1))
    reset = make_inputs(broker=Broker(True, 5, 9, 0), prev_broker=Broker(True, 5, 9, 7))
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
    assert [a.dedup_key for a in plan(warn)[0]] == ["orphan_rate:traffic:warn"]
    alerts, resolved = plan(page)
    assert [a.dedup_key for a in alerts] == ["orphan_rate:traffic:page"]
    assert "orphan_rate:traffic:warn" in resolved
