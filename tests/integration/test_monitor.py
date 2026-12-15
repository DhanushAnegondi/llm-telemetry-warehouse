from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from scripts.drills.devenv import ADMIN_DSN, APP_PASSWORD

from telemetry.monitor import Broker, apply, collect, evaluate

psycopg = pytest.importorskip("psycopg")
make_conninfo = psycopg.conninfo.make_conninfo

pytestmark = pytest.mark.integration

MIGRATIONS = sorted((Path(__file__).parents[2] / "sql/migrations").glob("*.sql"))
NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
BROKER = Broker(True, 1000, 0)

SEED = """
insert into ops.landing_file (kind, source, stream, first_offset, last_offset, event_hour, path,
  rows, bytes, wm_end_ns, landed_at)
values ('spans', 'traffic', 'otlp_spans', 0, 99, '2026-12-14 11:00Z', 'p', 100, 1, 1,
  '2026-12-14 11:00Z');
insert into mart.trace (trace_id, source, start_at, end_at, feature, tenant, prompt_version,
  provider, model, n_spans, n_calls, n_tools, n_errors, orphan_spans, depth, input_tokens,
  output_tokens, cache_read_tokens, cache_write_tokens, max_call_output_tokens, cost_usd,
  unpriced_calls, drill_priced, usage_source, payload_kept, first_file_id, last_file_id, closed_at)
select '\\x00000000000000000000000000000001', 'traffic', '2026-12-14 11:00Z', '2026-12-14 11:01Z',
  'chat', 't', 'v1', 'openai', 'm', 100, 1, 0, 0, 5, 1, 10, 10, 0, 0, 100, 1, 0, false,
  'provider', false, file_id, file_id, '2026-12-14 11:30Z'
from ops.landing_file;
insert into mart.trace (trace_id, source, start_at, end_at, feature, tenant, prompt_version,
  provider, model, n_spans, n_calls, n_tools, n_errors, orphan_spans, depth, input_tokens,
  output_tokens, cache_read_tokens, cache_write_tokens, max_call_output_tokens, cost_usd,
  unpriced_calls, drill_priced, usage_source, payload_kept, first_file_id, last_file_id, closed_at)
select decode(lpad(to_hex(n + 1), 32, '0'), 'hex'), 'traffic',
  '2026-12-07 11:00Z'::timestamptz + n * interval '1 day',
  '2026-12-07 11:01Z'::timestamptz + n * interval '1 day',
  'chat', 't', 'v1', 'openai', 'm', 1, 1, 0, 0, 0, 1, 10, 10, 0, 0, n * 10, 1, 0, false,
  'provider', false, 1, 1, '2026-12-01Z'
from generate_series(1, 4) as n;
insert into ops.stream_commit (consumer_id, stream, first_offset, last_offset, n_in, n_out, n_dlq,
  spans_decoded, spans_landed, spans_dup, spans_invalid, committed_at)
values ('lander', 'otlp_spans', 0, 99, 100, 100, 0, 100, 100, 0, 0, '2026-12-14 11:50Z');
insert into mart.cost_daily (day, source, feature, tenant, prompt_version, model, traces, calls,
  input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, cost_usd, unpriced_calls,
  max_file_id, price_hash)
select d, 'traffic', 'chat', 't', 'v1', 'm', 1, 1, 0, 0, 0, 0, case when d = '2026-12-13' then 14
  else 10 end, 0, 1, 'h'
from generate_series('2026-12-06'::date, '2026-12-13'::date, '1 day') as d;
insert into ops.metric (at, name, labels, value)
values ('2026-12-14 11:30Z', 'lander_pii_hits', '{"consumer": "lander"}', 2),
  ('2026-12-14 11:40Z', 'modeler_pass_s', '{}', 3);
"""
FIRING = {
    "orphan_span_rate:traffic:page",
    "cost_vs_baseline:chat:warn",
    "output_tokens_p95:v1:warn",
    "stream_lag_s:otlp_spans:page",
    "pii_leak_hits:lander:page",
    "trace_close_lag_p95_s:traffic:warn",
}
DATA_TABLES = ("mart.trace", "mart.cost_daily", "ops.stream_commit", "ops.landing_file")


@pytest.fixture
def db():
    name = f"ltw_m112_{uuid4().hex[:10]}"
    with psycopg.connect(ADMIN_DSN, autocommit=True, connect_timeout=3) as admin:
        admin.execute(psycopg.sql.SQL("create database {}").format(psycopg.sql.Identifier(name)))
        try:
            with psycopg.connect(make_conninfo(ADMIN_DSN, dbname=name), autocommit=True) as conn:
                for migration in MIGRATIONS:
                    conn.execute(migration.read_text())
                conn.execute(SEED)
                app = make_conninfo(ADMIN_DSN, dbname=name, user="ltw_app", password=APP_PASSWORD)
                with psycopg.connect(app, autocommit=True) as app_conn:
                    yield conn, app_conn
        finally:
            admin.execute(
                psycopg.sql.SQL("drop database {} with (force)").format(
                    psycopg.sql.Identifier(name)
                )
            )


def one_iteration(app_conn):
    findings = evaluate(collect(app_conn, NOW, BROKER, BROKER, None), NOW)
    return findings, apply(app_conn, findings, None)


def keys(admin):
    return {k for (k,) in admin.execute("select dedup_key from ops.alert")}


def test_alerts_are_written_once_across_iterations(db):
    admin, app = db
    findings, first = one_iteration(app)
    assert {a.dedup_key for a in first} == FIRING
    values = {f.result.check_id: f.result.value for f in findings}
    assert values["pii_leak_hits"] == 2.0
    assert values["stream_lag_s"] == 600.0
    assert values["trace_close_lag_p95_s"] == 1800.0
    assert values["modeler_pass_s"] == 3.0
    assert round(values["cost_vs_baseline"], 6) == 40.0
    assert round(values["output_tokens_p95"], 2) == 159.74
    later, second = one_iteration(app)
    assert second == []
    assert {f.result.check_id: f.result.value for f in later}["pii_leak_hits"] == 2.0
    assert keys(admin) == FIRING
    metrics = admin.execute("select count(*) from ops.metric where labels ? 'ok'").fetchone()[0]
    assert metrics == 2 * len(findings)


def test_a_cleared_alert_is_resolved_and_a_recurrence_alerts_again(db):
    admin, app = db
    one_iteration(app)
    admin.execute("update mart.trace set orphan_spans = 0")
    one_iteration(app)
    closed = {k for k in keys(admin) if k.startswith("orphan_span_rate:traffic:page#closed-")}
    assert len(closed) == 1
    admin.execute("update mart.trace set orphan_spans = 5")
    _, again = one_iteration(app)
    assert [a.dedup_key for a in again] == ["orphan_span_rate:traffic:page"]
    count = admin.execute("select count(*) from ops.alert where check_id = 'orphan_span_rate'")
    assert count.fetchone()[0] == 2


def checksums(admin):
    return [
        admin.execute(
            "select md5(coalesce(string_agg(t::text, '|' order by t::text), '')) "  # noqa: S608
            f"from {table} t"
        ).fetchone()
        for table in DATA_TABLES
    ]


def test_the_monitor_changes_no_data_table(db):
    admin, app = db
    before = checksums(admin)
    one_iteration(app)
    one_iteration(app)
    assert before == checksums(admin)


def test_webhooks_go_out_only_after_the_alert_transaction_commits(db, monkeypatch):
    admin, app = db
    seen = []

    def fake_notify(_url, a):
        row = admin.execute("select count(*) from ops.alert where dedup_key = %s", (a.dedup_key,))
        seen.append(row.fetchone()[0])
        return True

    monkeypatch.setattr("obskit.sink.notify", fake_notify)
    apply(app, evaluate(collect(app, NOW, BROKER, BROKER, None), NOW), "http://hook.invalid")
    assert seen == [1] * len(FIRING)


def test_the_alert_of_a_past_day_is_resolved_when_the_next_day_is_ok(db):
    admin, app = db
    one_iteration(app)
    admin.execute(
        "insert into mart.cost_daily (day, source, feature, tenant, prompt_version, model, traces,"
        " calls, input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, cost_usd,"
        " unpriced_calls, max_file_id, price_hash)"
        " values ('2026-12-14', 'traffic', 'chat', 't', 'v1', 'm', 1, 1, 0, 0, 0, 0, 10, 0, 1, 'h')"
    )
    one_iteration(app)
    closed = [k for k in keys(admin) if k.startswith("cost_vs_baseline:chat:warn#closed-")]
    assert len(closed) == 1
    settled = keys(admin)
    one_iteration(app)
    assert keys(admin) == settled


def test_a_bad_usage_metric_in_the_window_alerts_once(db):
    admin, app = db
    admin.execute(
        "insert into ops.metric (at, name, labels, value)"
        " values ('2026-12-14 11:45Z', 'bad_usage_calls', '{}', 2)"
    )
    findings, first = one_iteration(app)
    assert {f.result.check_id: f.result.value for f in findings}["bad_usage_calls"] == 2.0
    assert "bad_usage_calls:ops.metric:warn" in {a.dedup_key for a in first}
