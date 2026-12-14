import csv
import hashlib
import json
import os
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from dqkit import Skip, discover, main, run, violating_rows

psycopg = pytest.importorskip("psycopg")
sql = psycopg.sql
make_conninfo = psycopg.conninfo.make_conninfo

pytestmark = pytest.mark.integration

ADMIN_DSN = os.environ.get(
    "LTW_TEST_ADMIN_DSN", "postgresql://ltw_admin:ltw_dev_admin@127.0.0.1:55432/ltw"
)
APP_PASSWORD = os.environ.get("LTW_APP_PASSWORD") or "ltw_dev_app"
ROOT = Path(__file__).parents[2]
MIGRATIONS = sorted((ROOT / "sql/migrations").glob("*.sql"))
CHECKS = Path(os.environ.get("LTW_TEST_CHECKS_DIR", ROOT / "dq/checks"))

GPT = "gpt-3.5-turbo-0125"
HAIKU = "claude-haiku-5-5"
T0 = datetime(2024, 2, 17, 5, 43, tzinfo=UTC)
DAY = date(2024, 2, 17)
PRICE_HASH = "3f9a1c0b7e42"


@pytest.fixture
def db():
    name = f"ltw_m19_{uuid4().hex[:10]}"
    with psycopg.connect(ADMIN_DSN, autocommit=True, connect_timeout=3) as admin:
        admin.execute(sql.SQL("create database {}").format(sql.Identifier(name)))
        try:
            with psycopg.connect(make_conninfo(ADMIN_DSN, dbname=name), autocommit=True) as conn:
                for migration in MIGRATIONS:
                    conn.execute(migration.read_text())
                app = make_conninfo(ADMIN_DSN, dbname=name, user="ltw_app", password=APP_PASSWORD)
                yield SimpleNamespace(conn=conn, app=app)
        finally:
            admin.execute(sql.SQL("drop database {} with (force)").format(sql.Identifier(name)))


@pytest.fixture
def dirs(tmp_path, monkeypatch):
    found = SimpleNamespace(
        lake=tmp_path / "lake",
        data=tmp_path / "data",
        payloads=tmp_path / "payloads",
        evals=tmp_path / "evals",
    )
    for key, env in (
        ("lake", "LTW_LAKE"),
        ("data", "LTW_DATA"),
        ("payloads", "LTW_PAYLOADS"),
        ("evals", "LTW_EVALS"),
    ):
        getattr(found, key).mkdir()
        monkeypatch.setenv(env, str(getattr(found, key)))
    return found


def rows_of(db, name, day=None):
    [check] = [c for c in discover(CHECKS) if c.id == name]
    with psycopg.connect(db.app, autocommit=True) as conn:
        rows, _ = violating_rows(conn, check, day)
    return rows


def rules(rows):
    return sorted(r["rule_id"] for r in rows)


def put(conn, table, **cols):
    conn.execute(
        sql.SQL("insert into {} ({}) values ({})").format(
            sql.Identifier(*table.split(".")),
            sql.SQL(", ").join(map(sql.Identifier, cols)),
            sql.SQL(", ").join(sql.Placeholder() * len(cols)),
        ),
        list(cols.values()),
    )


def tid(n):
    return n.to_bytes(16, "big")


def thex(n):
    return tid(n).hex()


def trace(conn, n, **kw):
    row = dict(
        trace_id=tid(n),
        source="traffic",
        start_at=T0,
        end_at=T0,
        feature="f",
        tenant="t",
        prompt_version="p",
        provider="openai",
        model=GPT,
        n_spans=2,
        n_calls=1,
        n_tools=0,
        n_errors=0,
        orphan_spans=0,
        depth=2,
        input_tokens=100,
        output_tokens=50,
        cache_read_tokens=0,
        cache_write_tokens=0,
        max_call_output_tokens=50,
        cost_usd=Decimal("0.001"),
        unpriced_calls=0,
        drill_priced=False,
        usage_source="provider",
        payload_kept=False,
        first_file_id=1,
        last_file_id=1,
    )
    row.update(kw)
    put(conn, "mart.trace", **row)


def price(conn, provider, model, tier, valid_from, rates, drill=False):
    put(
        conn,
        "ref.price",
        provider=provider,
        model=model,
        min_prompt_tokens=tier,
        valid_from=valid_from,
        input_per_mtok=rates[0],
        output_per_mtok=rates[1],
        cache_read_per_mtok=rates[2] if len(rates) > 2 else None,
        cache_write_per_mtok=rates[3] if len(rates) > 3 else None,
        drill=drill,
        source_card="c",
        source_url="u",
        observed_on=date(2026, 12, 14),
    )


def landing(conn, source, hour, offset, wm=1, eor=None, landed_at=None, path=None):
    h = datetime.fromisoformat(hour).replace(tzinfo=UTC)
    extra = {} if landed_at is None else {"landed_at": landed_at}
    put(
        conn,
        "ops.landing_file",
        kind="spans",
        source=source,
        stream="otlp_spans",
        first_offset=offset,
        last_offset=offset,
        event_hour=h,
        rows=1,
        bytes=1,
        wm_end_ns=wm,
        eor_ns=eor,
        path=path or f"spans/{source}/{offset}",
        **extra,
    )


def daily(conn, day, n, group="g", source="traffic", model=GPT, cost="0.0007", **kw):
    row = dict(
        day=day,
        source=source,
        feature=group,
        tenant="t",
        prompt_version="p",
        model=model,
        traces=3,
        calls=3,
        input_tokens=300,
        output_tokens=60,
        cache_read_tokens=0,
        cache_write_tokens=0,
        cost_usd=Decimal(cost),
        unpriced_calls=0,
        max_file_id=n,
        price_hash=PRICE_HASH,
    )
    row.update(kw)
    put(conn, "mart.cost_daily", **row)


def hourly(conn, hour, group="g", source="traffic", model=GPT, cost="0.0003", **kw):
    row = dict(
        hour=datetime.fromisoformat(hour).replace(tzinfo=UTC),
        source=source,
        feature=group,
        tenant="t",
        prompt_version="p",
        model=model,
        traces=1,
        calls=1,
        input_tokens=100,
        output_tokens=20,
        cache_read_tokens=0,
        cache_write_tokens=0,
        cost_usd=Decimal(cost),
        unpriced_calls=0,
    )
    row.update(kw)
    put(conn, "mart.cost_hourly", **row)


def agree_day(conn):
    landing(conn, "traffic", "2024-02-17T05:00", 1)
    daily(conn, DAY, 1, "g", cost="0.0007", traces=3, calls=3, input_tokens=300, output_tokens=60)
    hourly(conn, "2024-02-17T05:00", "g", cost="0.0003")
    hourly(
        conn,
        "2024-02-17T06:00",
        "g",
        cost="0.0004",
        traces=2,
        calls=2,
        input_tokens=200,
        output_tokens=40,
    )


GOLD = pa.schema(
    [
        ("trace_id", pa.binary(16)),
        ("span_id", pa.binary(8)),
        ("source", pa.string()),
        ("cost_usd", pa.decimal128(38, 12)),
        ("input_tokens", pa.int64()),
        ("output_tokens", pa.int64()),
        ("cache_read_tokens", pa.int64()),
        ("cache_write_tokens", pa.int64()),
    ]
)


def gold(dirs, rows, day=DAY, source="traffic", n=5):
    folder = dirs.lake / f"gold/llm_calls/source={source}/day={day}/run-{n}-{PRICE_HASH}"
    folder.mkdir(parents=True, exist_ok=True)
    data = [
        dict(
            trace_id=tid(t),
            span_id=s.to_bytes(8, "big"),
            source=source,
            cost_usd=None if c is None else Decimal(c),
            input_tokens=i,
            output_tokens=o,
            cache_read_tokens=0,
            cache_write_tokens=0,
        )
        for t, s, c, i, o in rows
    ]
    pq.write_table(pa.Table.from_pylist(data, schema=GOLD), folder / "part-00000-x.parquet")
    return folder


GOLD_ROWS = [
    (1, 1, "0.000121500000", 105, 46),
    (2, 2, "0.000300000000", 100, 10),
    (2, 3, "0.000200000000", 50, 5),
    (4, 4, "0.000100000000", 10, 1),
    (4, 10, None, 20, 5),
]


def gold_pass_fixture(db, dirs):
    conn = db.conn
    daily(conn, DAY, 5)
    trace(conn, 1, cost_usd=Decimal("0.0001215"), input_tokens=105, output_tokens=46)
    trace(
        conn,
        2,
        n_calls=2,
        n_spans=3,
        cost_usd=Decimal("0.0005"),
        input_tokens=150,
        output_tokens=15,
    )
    trace(conn, 3, cost_usd=Decimal("0.009"), last_file_id=9)
    trace(
        conn,
        4,
        n_calls=2,
        unpriced_calls=1,
        cost_usd=Decimal("0.0001"),
        input_tokens=30,
        output_tokens=6,
    )
    trace(conn, 5, n_calls=0, model="unknown", cost_usd=Decimal(0), orphan_spans=1, n_spans=1)
    gold(dirs, GOLD_ROWS)


def test_trace_vs_gold_clean_state_passes(db, dirs):
    gold_pass_fixture(db, dirs)
    assert rows_of(db, "trace_vs_gold") == []


def test_trace_vs_gold_reports_a_duplicate_span_once_and_does_not_double_the_cost(db, dirs):
    gold_pass_fixture(db, dirs)
    gold(dirs, [*GOLD_ROWS, (2, 3, "0.000200000000", 50, 5)])
    got = rows_of(db, "trace_vs_gold")
    assert [(r["rule_id"], r["trace_id"], r["span_id"]) for r in got] == [
        ("duplicate_span", thex(2), (3).to_bytes(8, "big").hex())
    ]


@pytest.mark.parametrize(
    ("column", "value", "rule"),
    [
        ("cost_usd", Decimal("0.0001216"), "cost_differs"),
        ("input_tokens", 151, "tokens_differ"),
        ("output_tokens", 16, "tokens_differ"),
    ],
)
def test_trace_vs_gold_flags_the_one_trace_that_differs(db, dirs, column, value, rule):
    gold_pass_fixture(db, dirs)
    db.conn.execute(
        sql.SQL("update mart.trace set {} = %s where trace_id = %s").format(sql.Identifier(column)),
        (value, tid(2)),
    )
    got = rows_of(db, "trace_vs_gold")
    assert [(r["rule_id"], r["trace_id"]) for r in got] == [(rule, thex(2))]


def test_trace_vs_gold_flags_a_missing_run_and_a_gold_trace_the_mart_lacks(db, dirs):
    gold_pass_fixture(db, dirs)
    gold(dirs, [*GOLD_ROWS, (99, 7, "0.000100000000", 1, 1)])
    got = rows_of(db, "trace_vs_gold")
    assert [(r["rule_id"], r["trace_id"]) for r in got] == [
        ("gold_trace_missing_in_mart", thex(99))
    ]
    daily(db.conn, date(2024, 2, 18), 5)
    got = rows_of(db, "trace_vs_gold")
    assert [(r["rule_id"], r["day"]) for r in got if r["rule_id"] == "gold_run_missing"] == [
        ("gold_run_missing", "2024-02-18")
    ]


def rewrite_gold(dirs, change):
    folder = dirs.lake / f"gold/llm_calls/source=traffic/day={DAY}/run-5-{PRICE_HASH}"
    table = pq.read_table(folder / "part-00000-x.parquet").to_pylist()
    change(table)
    pq.write_table(pa.Table.from_pylist(table, schema=GOLD), folder / "part-00000-x.parquet")


def test_trace_vs_gold_a_null_cost_is_an_unpriced_call_the_mart_must_also_count(db, dirs):
    gold_pass_fixture(db, dirs)
    rewrite_gold(dirs, lambda table: table[1].update(cost_usd=None))
    got = rows_of(db, "trace_vs_gold")
    assert sorted((r["rule_id"], r["trace_id"]) for r in got) == [
        ("cost_differs", thex(2)),
        ("unpriced_differs", thex(2)),
    ]
    db.conn.execute(
        "update mart.trace set unpriced_calls = 1, cost_usd = 0.0002 where trace_id = %s", (tid(2),)
    )
    assert rows_of(db, "trace_vs_gold") == []


def test_trace_vs_gold_a_null_token_count_in_gold_is_one_violation(db, dirs):
    gold_pass_fixture(db, dirs)
    rewrite_gold(dirs, lambda table: table[1].update(input_tokens=None))
    got = rows_of(db, "trace_vs_gold")
    assert [(r["rule_id"], r["trace_id"]) for r in got] == [("gold_null_value", thex(2))]


def test_trace_vs_gold_skips_without_a_lake(db, monkeypatch):
    monkeypatch.delenv("LTW_LAKE", raising=False)
    with pytest.raises(Skip, match="LTW_LAKE"):
        rows_of(db, "trace_vs_gold")


def test_hourly_vs_daily_clean_state_passes(db):
    agree_day(db.conn)
    assert rows_of(db, "hourly_vs_daily") == []


@pytest.mark.parametrize(
    ("column", "value", "measure"),
    [
        ("cost_usd", Decimal("0.000700000001"), "cost_usd"),
        ("calls", 4, "calls"),
        ("unpriced_calls", 1, "unpriced_calls"),
    ],
)
def test_hourly_vs_daily_is_exact_on_every_measure(db, column, value, measure):
    agree_day(db.conn)
    db.conn.execute(
        sql.SQL("update mart.cost_daily set {} = %s").format(sql.Identifier(column)), (value,)
    )
    got = rows_of(db, "hourly_vs_daily")
    assert [(r["rule_id"], r["measure"]) for r in got] == [("measure_differs", measure)]


def test_hourly_vs_daily_flags_a_group_missing_on_either_side(db):
    agree_day(db.conn)
    daily(db.conn, DAY, 1, "only_daily")
    hourly(db.conn, "2024-02-17T07:00", "only_hourly")
    got = rows_of(db, "hourly_vs_daily")
    assert sorted((r["rule_id"], r["feature"]) for r in got) == [
        ("group_missing_in_daily", "only_hourly"),
        ("group_missing_in_hourly", "only_daily"),
    ]


def test_hourly_vs_daily_ignores_a_day_whose_daily_run_is_older_than_the_manifest(db):
    agree_day(db.conn)
    landing(db.conn, "traffic", "2024-02-17T09:00", 2)
    db.conn.execute("update mart.cost_daily set cost_usd = 9")
    assert rows_of(db, "hourly_vs_daily") == []


DUE_NS = int(datetime(2024, 2, 18, 3, tzinfo=UTC).timestamp()) * 10**9


def full_day_hourly(conn):
    for h in range(24):
        hourly(conn, f"2024-02-17T{h:02d}:00")


def test_hourly_vs_daily_fails_when_a_due_day_has_hourly_rows_and_no_daily_run(db):
    full_day_hourly(db.conn)
    landing(db.conn, "traffic", "2024-02-18T03:00", 1, wm=DUE_NS)
    got = rows_of(db, "hourly_vs_daily")
    assert [(r["rule_id"], r["day"], r["source"]) for r in got] == [
        ("group_missing_in_daily", "2024-02-17", "traffic")
    ]


def test_hourly_vs_daily_fails_on_an_idle_source_and_waits_for_a_day_that_is_not_due(db):
    full_day_hourly(db.conn)
    landing(db.conn, "traffic", "2024-02-17T05:00", 1, wm=5)
    assert rows_of(db, "hourly_vs_daily") == []
    landing(db.conn, "traffic", "2024-02-17T06:00", 2, wm=5, eor=5)
    got = rows_of(db, "hourly_vs_daily")
    assert [r["rule_id"] for r in got] == ["group_missing_in_daily"]


def test_daily_stale_flags_a_due_day_that_has_no_daily_run(db):
    full_day_hourly(db.conn)
    landing(db.conn, "traffic", "2024-02-17T05:00", 1, wm=5)
    assert rows_of(db, "daily_stale") == []
    landing(db.conn, "traffic", "2024-02-18T03:00", 2, wm=DUE_NS)
    got = rows_of(db, "daily_stale")
    assert [(r["rule_id"], r["day"], r["source"]) for r in got] == [
        ("daily_missing_for_due_day", "2024-02-17", "traffic")
    ]


def test_daily_stale_clean_state_passes_and_ignores_files_outside_the_day_window(db):
    agree_day(db.conn)
    landing(db.conn, "traffic", "2024-02-18T01:00", 2)
    landing(db.conn, "traffic", "2024-02-16T22:00", 3)
    landing(db.conn, "assistant", "2024-02-17T09:00", 4)
    assert rows_of(db, "daily_stale") == []


def test_daily_stale_flags_the_day_with_a_newer_file(db):
    agree_day(db.conn)
    landing(db.conn, "traffic", "2024-02-17T09:00", 2)
    got = rows_of(db, "daily_stale")
    assert [(r["rule_id"], r["day"], r["source"]) for r in got] == [
        ("daily_older_than_manifest", "2024-02-17", "traffic")
    ]


def price_fixture(conn, correction=True):
    price(conn, "openai", GPT, 0, "2024-01-25Z", (Decimal("0.5"), Decimal("1.5")))
    if correction:
        price(conn, "openai", GPT, 0, "2024-01-25Z", (Decimal("0.6"), Decimal("1.5")))
    price(conn, "openai", GPT, 0, "2024-06-01Z", (Decimal("0.4"), Decimal("1.2")))
    price(conn, "openai", GPT, 0, "2024-03-01Z", (Decimal("99"), Decimal("99")), drill=True)
    price(conn, "anthropic", HAIKU, 0, "2026-12-14Z", (Decimal("0.1"), Decimal("0.5")))
    price(conn, "anthropic", HAIKU, 100001, "2026-12-14Z", (Decimal("0.5"), Decimal("2.5")))


def mutant_prices(conn, upper):
    conn.execute(
        sql.SQL(
            "create or replace function ref.model_prices(include_drill boolean) returns table ("
            "price_id bigint, provider text, model text, min_prompt_tokens int, valid tstzrange,"
            " input_per_mtok numeric, output_per_mtok numeric, cache_read_per_mtok numeric,"
            " cache_write_per_mtok numeric, batch_factor numeric, drill boolean)"
            " language sql stable as $$ select price_id, provider, model, min_prompt_tokens,"
            " tstzrange(valid_from, {upper}), input_per_mtok, output_per_mtok,"
            " cache_read_per_mtok, cache_write_per_mtok, batch_factor, drill from ref.price"
            " where include_drill or not drill $$"
        ).format(upper=sql.SQL(upper))
    )


def test_price_scd2_clean_history_with_a_correction_and_a_drill_row_passes(db):
    price_fixture(db.conn)
    assert rows_of(db, "price_scd2") == []


def test_price_scd2_flags_a_gap(db):
    price_fixture(db.conn, correction=False)
    mutant_prices(db.conn, "valid_from + interval '1 day'")
    got = rows_of(db, "price_scd2")
    assert [(r["rule_id"], r["model"], r["min_prompt_tokens"]) for r in got] == [
        ("price_gap", GPT, 0)
    ]


def test_price_scd2_flags_an_overlap(db):
    price_fixture(db.conn, correction=False)
    mutant_prices(db.conn, "valid_from + interval '100 years'")
    got = rows_of(db, "price_scd2")
    assert [(r["rule_id"], r["model"], r["min_prompt_tokens"]) for r in got] == [
        ("price_overlap", GPT, 0)
    ]


def test_price_scd2_flags_an_open_range_that_is_not_the_newest(db):
    price_fixture(db.conn, correction=False)
    mutant_prices(db.conn, "null")
    got = rows_of(db, "price_scd2")
    assert [(r["rule_id"], r.get("model")) for r in got] == [("open_range_before_newer", GPT)]


def test_price_scd2_flags_a_tier_without_the_zero_tier(db):
    price_fixture(db.conn)
    price(
        db.conn, "anthropic", "claude-sonnet-5-5", 100001, "2026-12-14Z", (Decimal(1), Decimal(2))
    )
    got = rows_of(db, "price_scd2")
    assert [(r["rule_id"], r.get("model")) for r in got] == [
        ("tier_zero_missing", "claude-sonnet-5-5")
    ]


def test_drill_priced_is_zero_on_a_clean_state_and_names_the_trace_otherwise(db):
    trace(db.conn, 1)
    assert rows_of(db, "drill_priced") == []
    trace(db.conn, 2, drill_priced=True)
    got = rows_of(db, "drill_priced")
    assert [(r["rule_id"], r["trace_id"]) for r in got] == [("drill_priced", thex(2))]


def test_unpriced_calls_is_zero_on_a_clean_state_and_names_the_trace_otherwise(db):
    trace(db.conn, 1)
    assert rows_of(db, "unpriced_calls") == []
    trace(db.conn, 2, n_calls=3, unpriced_calls=1)
    got = rows_of(db, "unpriced_calls")
    assert [(r["rule_id"], r["trace_id"], r["unpriced_calls"]) for r in got] == [
        ("unpriced_calls", thex(2), 1)
    ]


def orphan_fixture(conn, orphans):
    last = datetime(2024, 2, 17, 5, 0, tzinfo=UTC)
    trace(conn, 1, start_at=last, end_at=last, n_spans=1000, orphan_spans=orphans)
    old = last - timedelta(hours=24)
    trace(conn, 2, start_at=old, end_at=old, n_spans=100, orphan_spans=500)
    trace(conn, 3, source="assistant", start_at=last, end_at=last, n_spans=10, orphan_spans=0)


def test_orphan_rate_passes_at_exactly_0_1_percent_and_ignores_hours_outside_the_window(db):
    orphan_fixture(db.conn, 1)
    assert rows_of(db, "orphan_rate") == []


@pytest.mark.parametrize(
    ("orphans", "rule"),
    [
        (2, "orphan_rate_over_0_1pct"),
        (10, "orphan_rate_over_0_1pct"),
        (11, "orphan_rate_over_1pct"),
    ],
)
def test_orphan_rate_grades_the_rate_per_source(db, orphans, rule):
    orphan_fixture(db.conn, orphans)
    got = rows_of(db, "orphan_rate")
    assert [(r["rule_id"], r["source"]) for r in got] == [(rule, "traffic")]


def write_invoice(dirs, lines):
    folder = dirs.data / "invoice"
    folder.mkdir(exist_ok=True)
    with (folder / "openai-2024-02.csv").open("w", newline="") as handle:
        out = csv.writer(handle)
        out.writerow(
            "provider,model,calls,input_tokens,output_tokens,cached_input_tokens,cost_usd,"
            "price_source".split(",")
        )
        for model, cost in lines:
            out.writerow(["openai", model, 10, 1, 1, 0, cost, "oa"])


def invoice_fixture(db, dirs, invoice):
    daily(db.conn, DAY, 1, "a", model=GPT, cost="100")
    daily(db.conn, date(2024, 2, 20), 1, "b", model="gpt-4-1106-preview", cost="200")
    daily(db.conn, date(2024, 3, 1), 1, "c", model=GPT, cost="9999")
    daily(db.conn, date(2024, 1, 31), 1, "d", model=GPT, cost="9999")
    daily(db.conn, DAY, 1, "e", source="assistant", model=HAIKU, cost="9999")
    write_invoice(dirs, invoice)


def test_invoice_month_passes_within_two_percent_per_model_and_in_total(db, dirs):
    invoice_fixture(db, dirs, [(GPT, "101.5"), ("gpt-4-1106-preview", "199")])
    assert rows_of(db, "invoice_month") == []


def test_invoice_month_flags_one_model_over_two_percent(db, dirs):
    invoice_fixture(db, dirs, [(GPT, "103"), ("gpt-4-1106-preview", "200")])
    got = rows_of(db, "invoice_month")
    assert [(r["rule_id"], r.get("model")) for r in got] == [("model_off_over_2pct", GPT)]


def test_invoice_month_flags_the_total_and_each_model_when_everything_is_off(db, dirs):
    invoice_fixture(db, dirs, [(GPT, "110"), ("gpt-4-1106-preview", "220")])
    got = rows_of(db, "invoice_month")
    assert rules(got) == ["model_off_over_2pct", "model_off_over_2pct", "month_total_off_over_2pct"]


def test_invoice_month_flags_a_model_on_one_side_only_and_a_blank_cost(db, dirs):
    invoice_fixture(db, dirs, [(GPT, "100"), ("gpt-4-1106-preview", "200"), ("gpt-4-0613", "1")])
    got = rows_of(db, "invoice_month")
    assert [
        (r["rule_id"], r["model"]) for r in got if r["rule_id"] != "month_total_off_over_2pct"
    ] == [("model_missing_in_pipeline", "gpt-4-0613")]
    write_invoice(dirs, [(GPT, ""), ("gpt-4-1106-preview", "200")])
    got = rows_of(db, "invoice_month")
    assert ("invoice_cost_missing", GPT) in [(r["rule_id"], r.get("model")) for r in got]


def test_invoice_month_skips_with_a_message_when_the_invoice_or_the_month_is_absent(db, dirs):
    daily(db.conn, DAY, 1, "a", cost="100")
    with pytest.raises(Skip, match="openai-2024-02.csv"):
        rows_of(db, "invoice_month")
    write_invoice(dirs, [(GPT, "100")])
    db.conn.execute("delete from mart.cost_daily")
    with pytest.raises(Skip, match="mart.cost_daily"):
        rows_of(db, "invoice_month")


LOG_TIME = "2026-12-14T10:00:00Z"


def log_line(trace_n, span_n, inp, out, read=0, write=0, response=None, hour1=0, **usage):
    return {
        "response_id": response or f"msg_{trace_n}_{span_n}",
        "model": HAIKU,
        "trace_id": thex(trace_n),
        "span_id": span_n.to_bytes(8, "big").hex(),
        "started_at": LOG_TIME,
        "ended_at": LOG_TIME,
        "usage": {
            "input_tokens": inp,
            "output_tokens": out,
            "cache_read_input_tokens": read,
            "cache_creation_input_tokens": write,
            "cache_creation": {
                "ephemeral_5m_input_tokens": write,
                "ephemeral_1h_input_tokens": hour1,
            },
            **usage,
        },
    }


def write_log(dirs, lines):
    folder = dirs.data / "assistant"
    folder.mkdir(exist_ok=True)
    (folder / "usage.jsonl").write_text("".join(json.dumps(line) + "\n" for line in lines))


def usage_fixture(db, dirs):
    price(
        db.conn,
        "anthropic",
        HAIKU,
        0,
        "2026-12-14Z",
        (Decimal("0.1"), Decimal("0.5"), Decimal("0.01"), Decimal("0.125")),
    )
    price(
        db.conn,
        "anthropic",
        HAIKU,
        100001,
        "2026-12-14Z",
        (Decimal("0.5"), Decimal("2.5"), Decimal("0.05"), Decimal("0.625")),
    )
    common = dict(source="assistant", provider="anthropic", model=HAIKU, feature="ltw-assistant")
    trace(
        db.conn,
        1,
        **common,
        n_calls=2,
        input_tokens=3500,
        output_tokens=500,
        cache_read_tokens=400,
        cache_write_tokens=100,
        cost_usd=Decimal("0.000566500000"),
    )
    trace(
        db.conn,
        2,
        **common,
        n_calls=1,
        input_tokens=10,
        output_tokens=5,
        cost_usd=Decimal("0.000003500000"),
    )
    write_log(
        dirs,
        [log_line(1, 1, 1000, 200, 400, 100), log_line(1, 2, 2000, 300), log_line(2, 3, 10, 5)],
    )


def test_assistant_usage_clean_log_matches_the_mart(db, dirs):
    usage_fixture(db, dirs)
    assert rows_of(db, "assistant_usage") == []


def test_assistant_usage_a_null_cache_field_counts_as_zero(db, dirs):
    usage_fixture(db, dirs)
    lines = [
        log_line(1, 1, 1000, 200, 400, 100),
        log_line(1, 2, 2000, 300, None, None),
        log_line(2, 3, 10, 5),
    ]
    write_log(dirs, lines)
    assert rows_of(db, "assistant_usage") == []


def test_assistant_usage_flags_each_disagreement_on_its_own_key(db, dirs):
    usage_fixture(db, dirs)
    db.conn.execute("update mart.trace set n_calls = 1 where trace_id = %s", (tid(1),))
    got = rows_of(db, "assistant_usage")
    assert [(r["rule_id"], r["trace_id"]) for r in got] == [("calls_differ", thex(1))]


def test_assistant_usage_flags_tokens_cost_and_one_sided_traces(db, dirs):
    usage_fixture(db, dirs)
    db.conn.execute("update mart.trace set output_tokens = 6 where trace_id = %s", (tid(2),))
    assert [(r["rule_id"], r["trace_id"]) for r in rows_of(db, "assistant_usage")] == [
        ("tokens_differ", thex(2))
    ]
    db.conn.execute("update mart.trace set output_tokens = 5 where trace_id = %s", (tid(2),))
    db.conn.execute("update mart.trace set cost_usd = 0.0006 where trace_id = %s", (tid(1),))
    assert rules(rows_of(db, "assistant_usage")) == ["cost_off_over_2pct"]
    db.conn.execute(
        "update mart.trace set cost_usd = 0.000566500000 where trace_id = %s", (tid(1),)
    )
    trace(db.conn, 7, source="assistant", provider="anthropic", model=HAIKU)
    write_log(
        dirs,
        [
            log_line(1, 1, 1000, 200, 400, 100),
            log_line(1, 2, 2000, 300),
            log_line(2, 3, 10, 5),
            log_line(8, 9, 1, 1),
        ],
    )
    got = rows_of(db, "assistant_usage")
    assert sorted((r["rule_id"], r["trace_id"]) for r in got) == [
        ("log_trace_missing_in_mart", thex(8)),
        ("mart_trace_missing_in_log", thex(7)),
    ]


def test_assistant_usage_flags_a_one_hour_cache_write_and_a_repeated_response_id(db, dirs):
    usage_fixture(db, dirs)
    write_log(
        dirs,
        [
            log_line(1, 1, 1000, 200, 400, 100, hour1=7),
            log_line(1, 2, 2000, 300),
            log_line(2, 3, 10, 5, response="msg_1_2"),
        ],
    )
    got = rows_of(db, "assistant_usage")
    assert sorted((r["rule_id"], r["response_id"]) for r in got) == [
        ("cache_1h_write", "msg_1_1"),
        ("duplicate_response_id", "msg_1_2"),
    ]


def test_assistant_usage_skips_without_a_log(db, dirs):
    with pytest.raises(Skip, match="usage.jsonl"):
        rows_of(db, "assistant_usage")


EMAIL = "someone@example.org"
PHONE = "415-555-0132"


def write_payloads(dirs, contents):
    folder = dirs.payloads / "payloads/source=traffic/event_date=2024-02-17/hour=05"
    folder.mkdir(parents=True, exist_ok=True)
    table = pa.table({"content_json": pa.array(contents, pa.string())})
    pq.write_table(table, folder / "payloads-1.parquet")


def write_items(dirs, dataset, version, messages, outputs=None):
    folder = dirs.evals / f"datasets/{dataset}/v{version}"
    folder.mkdir(parents=True, exist_ok=True)
    n = len(messages)
    table = pa.table(
        {
            "item_id": [f"i{k}" for k in range(n)],
            "messages_json": pa.array(messages, pa.string()),
            "reference_output_json": pa.array(outputs or ["[]"] * n, pa.string()),
        }
    )
    pq.write_table(table, folder / "items.parquet")
    return folder / "items.parquet"


def register(db, dirs, dataset, version, path, sha=None, **kw):
    put(
        db.conn,
        "eval.dataset_version",
        dataset=dataset,
        version=version,
        path=str(path.relative_to(dirs.evals)),
        sha256=sha or hashlib.sha256(path.read_bytes()).hexdigest(),
        n_items=1,
        sampler=json.dumps({}),
        source_window="[2024-02-01Z,2024-03-01Z)",
        **kw,
    )


def test_payload_leak_masked_and_null_content_pass(db, dirs):
    write_payloads(dirs, ['[{"content":"mail me at ****"}]', None, '"plain text"'])
    assert rows_of(db, "payload_leak") == []


def test_payload_leak_names_file_and_row_but_never_prints_the_text(db, dirs):
    write_payloads(dirs, ['"fine"', f'[{{"content":"write {EMAIL} or call {PHONE}"}}]'])
    got = rows_of(db, "payload_leak")
    assert [(r["rule_id"], r["row"]) for r in got] == [("payload_leak", 1), ("payload_leak", 1)]
    assert EMAIL not in json.dumps(got) and PHONE not in json.dumps(got)


def test_payload_leak_scans_every_live_eval_version(db, dirs):
    clean = write_items(dirs, "wildchat-en", 1, ['[{"content":"hi"}]'])
    register(db, dirs, "wildchat-en", 1, clean)
    assert rows_of(db, "payload_leak") == []
    dirty = write_items(dirs, "wildchat-en", 2, ['[{"content":"ok"}]'], [f'"{EMAIL}"'])
    register(db, dirs, "wildchat-en", 2, dirty)
    got = rows_of(db, "payload_leak")
    assert [(r["rule_id"], r["dataset"], r["version"], r["item_id"], r["column"]) for r in got] == [
        ("eval_leak", "wildchat-en", 2, "i0", "reference_output_json")
    ]


def test_payload_leak_skips_when_no_store_exists(db, dirs, monkeypatch):
    monkeypatch.delenv("LTW_PAYLOADS")
    monkeypatch.delenv("LTW_EVALS")
    with pytest.raises(Skip, match="LTW_PAYLOADS"):
        rows_of(db, "payload_leak")


def test_eval_version_immutable_clean_and_retired_versions_pass(db, dirs):
    path = write_items(dirs, "wildchat-en", 1, ["a", "b"])
    register(db, dirs, "wildchat-en", 1, path)
    (path.parent / "manifest.json").write_text(
        json.dumps({"sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
    )
    old = write_items(dirs, "old", 1, ["x"])
    register(db, dirs, "old", 1, old, deleted_at=datetime(2026, 12, 1, tzinfo=UTC))
    old.write_bytes(b"retired and rewritten")
    assert rows_of(db, "eval_version_immutable") == []


def test_eval_version_immutable_flags_a_single_changed_byte(db, dirs):
    path = write_items(dirs, "wildchat-en", 1, ["a", "b"])
    register(db, dirs, "wildchat-en", 1, path)
    other = write_items(dirs, "wildchat-en", 2, ["c"])
    register(db, dirs, "wildchat-en", 2, other)
    path.write_bytes(path.read_bytes() + b"\x00")
    got = rows_of(db, "eval_version_immutable")
    assert [(r["rule_id"], r["dataset"], r["version"]) for r in got] == [
        ("sha256_changed", "wildchat-en", 1)
    ]


def test_eval_version_immutable_flags_a_missing_file_and_a_manifest_that_disagrees(db, dirs):
    gone = write_items(dirs, "gone", 1, ["a"])
    register(db, dirs, "gone", 1, gone)
    gone.unlink()
    kept = write_items(dirs, "kept", 1, ["a"])
    register(db, dirs, "kept", 1, kept)
    (kept.parent / "manifest.json").write_text(json.dumps({"sha256": "0" * 64}))
    got = rows_of(db, "eval_version_immutable")
    assert sorted((r["rule_id"], r["dataset"]) for r in got) == [
        ("dataset_file_missing", "gone"),
        ("manifest_sha_differs", "kept"),
    ]


def test_eval_version_immutable_skips_with_no_versions_registered(db, dirs):
    with pytest.raises(Skip, match="eval.dataset_version"):
        rows_of(db, "eval_version_immutable")


REFERENCED = [
    (
        "mart",
        "trace",
        [
            "trace_id",
            "source",
            "start_at",
            "hour",
            "n_spans",
            "n_calls",
            "orphan_spans",
            "input_tokens",
            "output_tokens",
            "cache_read_tokens",
            "cache_write_tokens",
            "cost_usd",
            "unpriced_calls",
            "drill_priced",
            "last_file_id",
        ],
    ),
    (
        "mart",
        "cost_hourly",
        [
            "hour",
            "source",
            "feature",
            "tenant",
            "prompt_version",
            "model",
            "traces",
            "calls",
            "input_tokens",
            "output_tokens",
            "cache_read_tokens",
            "cache_write_tokens",
            "cost_usd",
            "unpriced_calls",
        ],
    ),
    (
        "mart",
        "cost_daily",
        [
            "day",
            "source",
            "feature",
            "tenant",
            "prompt_version",
            "model",
            "traces",
            "calls",
            "input_tokens",
            "output_tokens",
            "cache_read_tokens",
            "cache_write_tokens",
            "cost_usd",
            "unpriced_calls",
            "max_file_id",
            "price_hash",
        ],
    ),
    ("ops", "landing_file", ["file_id", "kind", "source", "event_hour"]),
    ("ref", "price", ["provider", "model", "min_prompt_tokens", "valid_from"]),
    ("eval", "dataset_version", ["dataset", "version", "path", "sha256", "deleted_at"]),
]


REFERENCED += [
    ("mart", "trace", ["end_at", "model", "feature", "tenant", "prompt_version"]),
    ("ops", "landing_file", ["path", "landed_at", "first_offset", "wm_end_ns", "eor_ns"]),
    ("eval", "run", ["run_id", "judge_fingerprint"]),
    ("eval", "judgment", ["run_id"]),
    ("eval", "calibration", ["fingerprint"]),
]


def test_every_column_a_check_reads_is_not_null_except_the_one_that_marks_retirement(db):
    nullable = db.conn.execute(
        "select table_schema, table_name, column_name from information_schema.columns"
        " where is_nullable = 'YES' and (table_schema, table_name, column_name) in"
        " (select s, t, c from unnest(%s::text[], %s::text[], %s::text[]) as x (s, t, c))",
        (
            [s for s, _, cols in REFERENCED for _ in cols],
            [t for _, t, cols in REFERENCED for _ in cols],
            [c for _, _, cols in REFERENCED for c in cols],
        ),
    ).fetchall()
    assert sorted(nullable) == [
        ("eval", "dataset_version", "deleted_at"),
        ("ops", "landing_file", "eor_ns"),
    ]


def spans_file(db, dirs, rows, offset=1, hour="2024-02-17T05:00", write=True):
    h = datetime.fromisoformat(hour)
    rel = f"spans/source=traffic/event_date={h:%Y-%m-%d}/hour={h:%H}/f{offset}.parquet"
    target = dirs.lake / rel
    cols = [
        "trace_id",
        "span_id",
        "input_tokens",
        "output_tokens",
        "cache_read_tokens",
        "cache_write_tokens",
    ]
    data = [
        dict(zip(cols, (tid(t), n.to_bytes(8, "big"), *rest), strict=True)) for t, n, *rest in rows
    ]
    schema = pa.schema(
        [("trace_id", pa.binary(16)), ("span_id", pa.binary(8))]
        + [(c, pa.int64()) for c in cols[2:]]
    )
    if write:
        target.parent.mkdir(parents=True, exist_ok=True)
        pq.write_table(pa.Table.from_pylist(data, schema=schema), target)
    landing(db.conn, "traffic", hour, offset, path=rel)


GOOD_SPANS = [(1, 1, 100, 10, 40, 60), (1, 2, 5, 1, 0, 0), (2, 3, None, None, None, None)]


def test_bad_usage_a_landed_file_missing_from_the_lake_is_a_row(db, dirs):
    spans_file(db, dirs, GOOD_SPANS)
    spans_file(db, dirs, GOOD_SPANS, offset=2, write=False)
    got = rows_of(db, "bad_usage")
    assert [(r["rule_id"], r["file"].endswith("f2.parquet")) for r in got] == [
        ("landing_file_missing", True)
    ]


def test_bad_usage_scopes_by_day_and_by_the_last_run(db, dirs):
    bad = (3, 9, 100, -1, 0, 0)
    spans_file(db, dirs, [*GOOD_SPANS, bad], offset=1, hour="2024-02-17T05:00")
    spans_file(db, dirs, GOOD_SPANS, offset=2, hour="2024-02-18T05:00")
    assert [r["rule_id"] for r in rows_of(db, "bad_usage", date(2024, 2, 17))] == [
        "negative_token_count"
    ]
    assert rows_of(db, "bad_usage", date(2024, 2, 18)) == []
    assert len(rows_of(db, "bad_usage")) == 1
    db.conn.execute(
        "insert into ops.dq_result (run_id, check_id, ran_at, status, violations)"
        " values (%s, 'bad_usage', now() + interval '1 hour', 'pass', 0)",
        (uuid4(),),
    )
    assert rows_of(db, "bad_usage") == []
    assert len(rows_of(db, "bad_usage", date(2024, 2, 17))) == 1


def test_bad_usage_clean_calls_pass_including_cache_equal_to_input_and_null_counts(db, dirs):
    spans_file(db, dirs, GOOD_SPANS)
    assert rows_of(db, "bad_usage") == []


@pytest.mark.parametrize(
    ("bad", "rule"),
    [
        ((3, 9, 100, 10, 41, 60), "cache_exceeds_input"),
        ((3, 9, 100, 10, 0, 101), "cache_exceeds_input"),
        ((3, 9, 100, -1, 0, 0), "negative_token_count"),
        ((3, 9, 100, 10, 0, -5), "negative_token_count"),
    ],
)
def test_bad_usage_names_the_one_bad_call(db, dirs, bad, rule):
    spans_file(db, dirs, [*GOOD_SPANS, bad])
    got = rows_of(db, "bad_usage")
    assert [(r["rule_id"], r["trace_id"], r["span_id"]) for r in got] == [
        (rule, thex(3), (9).to_bytes(8, "big").hex())
    ]


def test_bad_usage_skips_without_a_lake(db, monkeypatch):
    monkeypatch.delenv("LTW_LAKE", raising=False)
    with pytest.raises(Skip, match="LTW_LAKE"):
        rows_of(db, "bad_usage")


FILES = {
    "ok.error.sql": "select 1 as k where false",
    "bad.warn.sql": "select 'r' as rule_id, k from (values (1),(2),(3),(4),(5),(6),(7)) as t (k)",
    "broken.error.sql": "select * from no_such_table",
    "pyfail.error.py": "def check(conn):\n    return [{'rule_id': 'x'}]\n",
    "pyboom.warn.py": "def check(conn):\n    raise RuntimeError('boom')\n",
    "pyskipwarn.warn.py": "from dqkit import Skip\n\n\ndef check(c):\n    raise Skip('no file')\n",
    "pyskip.error.py": "from dqkit import Skip\n\n\ndef check(c):\n    raise Skip('no file')\n",
}


def make_dir(tmp_path, names):
    for name in names:
        (tmp_path / name).write_text(FILES[name])
    return tmp_path


def test_run_records_pass_fail_and_error_in_ops_dq_result_and_records_a_skip(db, tmp_path):
    folder = make_dir(tmp_path, list(FILES))
    run_id = uuid4()
    with psycopg.connect(db.app, autocommit=True) as conn:
        got = run(conn, discover(folder), run_id)
    assert [(o.check.id, o.status, o.violations) for o in got] == [
        ("bad", "fail", 7),
        ("broken", "error", 0),
        ("ok", "pass", 0),
        ("pyboom", "error", 0),
        ("pyfail", "fail", 1),
        ("pyskip", "skip", 0),
        ("pyskipwarn", "skip", 0),
    ]
    assert [o.note for o in got if o.status == "skip"] == ["no file", "no file"]
    stored = db.conn.execute(
        "select check_id, status, violations, jsonb_array_length(sample) from ops.dq_result"
        " where run_id = %s order by check_id",
        (run_id,),
    ).fetchall()
    assert stored == [
        ("bad", "fail", 7, 5),
        ("broken", "error", 0, 1),
        ("ok", "pass", 0, None),
        ("pyboom", "error", 0, 1),
        ("pyfail", "fail", 1, 1),
        ("pyskip", "skip", 0, 1),
        ("pyskipwarn", "skip", 0, 1),
    ]


def test_a_check_that_writes_is_rolled_back_and_still_recorded(db, tmp_path):
    (tmp_path / "vandal.error.sql").write_text(
        "insert into ops.metric (at, name, labels, value) values (now(), 'x', '{}', 1)"
        " returning name"
    )
    with psycopg.connect(db.app, autocommit=True) as conn:
        [outcome] = run(conn, discover(tmp_path), uuid4())
    assert outcome.violations == 1
    assert db.conn.execute("select count(*) from ops.metric where name = 'x'").fetchone() == (0,)


def test_the_true_violation_count_is_kept_when_the_stored_sample_is_capped(db, tmp_path):
    (tmp_path / "flood.error.sql").write_text("select k from generate_series(1, 1500) as t (k)")
    run_id = uuid4()
    with psycopg.connect(db.app, autocommit=True) as conn:
        [outcome] = run(conn, discover(tmp_path), run_id)
        rows, total = violating_rows(conn, outcome.check)
    assert (outcome.violations, len(rows), total) == (1500, 1000, 1500)
    stored = db.conn.execute(
        "select violations, jsonb_array_length(sample) from ops.dq_result where run_id = %s",
        (run_id,),
    ).fetchone()
    assert stored == (1500, 5)


@pytest.mark.parametrize(
    ("names", "code"),
    [
        (["ok.error.sql"], 0),
        (["bad.warn.sql"], 0),
        (["pyfail.error.py"], 1),
        (["pyskip.error.py"], 1),
        (["pyskip.error.py", "ok.error.sql"], 1),
        (["pyskipwarn.warn.py"], 0),
        (["bad.warn.sql", "broken.error.sql"], 2),
        (["pyboom.warn.py"], 2),
    ],
)
def test_main_exit_code_gates_on_error_severity_violations(db, tmp_path, monkeypatch, names, code):
    monkeypatch.setenv("PG_DSN", db.app)
    monkeypatch.setenv("DQ_CHECKS_DIR", str(make_dir(tmp_path, names)))
    assert main([]) == code


def test_main_allow_skip_names_the_skips_that_may_pass(db, tmp_path, monkeypatch):
    monkeypatch.setenv("PG_DSN", db.app)
    monkeypatch.setenv("DQ_CHECKS_DIR", str(make_dir(tmp_path, ["pyskip.error.py"])))
    assert main(["--allow-skip", "other"]) == 1
    assert main(["--allow-skip", "pyskip"]) == 0


def test_main_day_reaches_a_check_that_takes_a_day(db, tmp_path, monkeypatch):
    body = "def check(conn, day=None):\n    return [{'rule_id': str(day)}]\n"
    (tmp_path / "dayed.warn.py").write_text(body)
    monkeypatch.setenv("PG_DSN", db.app)
    monkeypatch.setenv("DQ_CHECKS_DIR", str(tmp_path))
    assert main(["--day", "2024-02-17"]) == 0
    sample = db.conn.execute("select sample from ops.dq_result").fetchone()[0]
    assert sample == [{"rule_id": "2024-02-17"}]


def test_main_only_runs_the_named_check(db, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PG_DSN", db.app)
    monkeypatch.setenv(
        "DQ_CHECKS_DIR", str(make_dir(tmp_path, ["ok.error.sql", "pyfail.error.py"]))
    )
    assert main(["run", "--only", "ok"]) == 0
    assert capsys.readouterr().out.splitlines() == ["pass error ok 0"]


ERROR_SKIPS = [
    "assistant_usage",
    "eval_version_immutable",
    "invoice_month",
    "payload_leak",
    "trace_vs_gold",
]


def test_the_shipped_checks_pass_or_skip_on_a_migrated_empty_database(
    db, dirs, monkeypatch, capsys
):
    for env in ("LTW_LAKE", "LTW_DATA", "LTW_PAYLOADS", "LTW_EVALS"):
        monkeypatch.delenv(env)
    monkeypatch.setenv("PG_DSN", db.app)
    monkeypatch.setenv("DQ_CHECKS_DIR", str(CHECKS))
    assert main([]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert [line.split()[0] for line in lines].count("fail") == 0
    assert sorted(line.split()[2] for line in lines if line.startswith("skip")) == sorted(
        [*ERROR_SKIPS, "bad_usage", "landing_orphans"]
    )
    allowed = [arg for name in ERROR_SKIPS for arg in ("--allow-skip", name)]
    assert main(allowed) == 0


def hour_row(conn, hour, **kw):
    hourly(conn, hour, "f", **kw)


def two_traces_one_hour(conn):
    trace(conn, 1, cost_usd=Decimal("0.0003"))
    trace(conn, 2, n_calls=2, cost_usd=Decimal("0.0004"))
    hour_row(
        conn,
        "2024-02-17T05:00",
        traces=2,
        calls=3,
        input_tokens=200,
        output_tokens=100,
        cost="0.0007",
    )


def test_hourly_equals_traces_passes_when_hourly_is_the_group_by_of_traces(db):
    two_traces_one_hour(db.conn)
    trace(db.conn, 3, n_calls=0, model="unknown", cost_usd=Decimal(0))
    assert rows_of(db, "hourly_equals_traces") == []


@pytest.mark.parametrize(
    ("column", "value", "measure"),
    [("cost_usd", Decimal("0.000700000001"), "cost_usd"), ("calls", 4, "calls")],
)
def test_hourly_equals_traces_is_exact_on_every_measure(db, column, value, measure):
    two_traces_one_hour(db.conn)
    db.conn.execute(
        sql.SQL("update mart.cost_hourly set {} = %s").format(sql.Identifier(column)), (value,)
    )
    got = rows_of(db, "hourly_equals_traces")
    assert [(r["rule_id"], r["measure"]) for r in got] == [("measure_differs", measure)]


def test_hourly_equals_traces_flags_a_group_missing_on_either_side(db):
    two_traces_one_hour(db.conn)
    trace(db.conn, 9, feature="only_trace")
    hour_row(db.conn, "2024-02-17T07:00", model="only_hourly")
    got = rows_of(db, "hourly_equals_traces")
    assert sorted((r["rule_id"], r["model"]) for r in got) == [
        ("group_missing_in_hourly", GPT),
        ("group_missing_in_traces", "only_hourly"),
    ]


LATE = datetime(2024, 2, 17, 5, 30, tzinfo=UTC)


def test_event_time_range_passes_at_both_bounds_and_flags_each_side_once(db):
    landing(db.conn, "traffic", "2023-04-01T00:00", 1, landed_at=T0)
    landing(db.conn, "traffic", "2024-02-17T06:00", 2, landed_at=LATE)
    assert rows_of(db, "event_time_range") == []
    landing(db.conn, "traffic", "2023-03-31T23:00", 3, landed_at=T0)
    landing(db.conn, "traffic", "2024-02-17T07:00", 4, landed_at=LATE)
    got = rows_of(db, "event_time_range")
    assert sorted((r["rule_id"], r["first_offset"]) for r in got) == [
        ("event_hour_after_landed_plus_1h", 4),
        ("event_hour_before_2023_04", 3),
    ]


FP = "a" * 64


def judged(db, calibrated, judgments=True):
    conn = db.conn
    put(
        conn,
        "eval.judge_version",
        fingerprint=FP,
        judge_model="m",
        prompt_sha256="p",
        rubric_version="r",
        params=json.dumps({}),
    )
    put(
        conn,
        "eval.dataset_version",
        dataset="d",
        version=1,
        path="p",
        sha256="0" * 64,
        n_items=1,
        sampler=json.dumps({}),
        source_window="[2024-02-01Z,2024-03-01Z)",
    )
    run_id = uuid4()
    put(
        conn,
        "eval.run",
        run_id=run_id,
        dataset="d",
        version=1,
        prompt_version="v",
        prompt_sha256="s",
        gen_model="g",
        judge_fingerprint=FP,
        status="done",
        started_at=T0,
    )
    if judgments:
        put(
            conn,
            "eval.judgment",
            **{"run_id": run_id, "item_id": "i", "rubric_item": "correct", "pass": True},
        )
    if calibrated:
        put(
            conn,
            "eval.calibration",
            fingerprint=FP,
            rubric_item="correct",
            label_set="hs2",
            n=300,
            kappa=Decimal("0.7"),
            kappa_ci_low=Decimal("0.6"),
            kappa_ci_high=Decimal("0.8"),
            judge_pass_rate=Decimal("0.8"),
            human_pass_rate=Decimal("0.8"),
            low_prevalence=False,
            passed=True,
            run_at=T0,
        )
    return run_id


def test_judge_fingerprint_passes_for_a_calibrated_fingerprint(db):
    judged(db, calibrated=True)
    assert rows_of(db, "judge_fingerprint") == []


def test_judge_fingerprint_flags_results_under_an_uncalibrated_fingerprint(db):
    run_id = judged(db, calibrated=False)
    got = rows_of(db, "judge_fingerprint")
    assert [(r["rule_id"], r["run_id"]) for r in got] == [
        ("run_under_uncalibrated_fingerprint", str(run_id))
    ]


def test_judge_fingerprint_ignores_a_run_with_no_results(db):
    judged(db, calibrated=False, judgments=False)
    assert rows_of(db, "judge_fingerprint") == []


def test_mixed_model_traces_names_the_mixed_trace(db):
    trace(db.conn, 1)
    assert rows_of(db, "mixed_model_traces") == []
    trace(db.conn, 2, model="mixed", n_calls=2)
    got = rows_of(db, "mixed_model_traces")
    assert [(r["rule_id"], r["trace_id"]) for r in got] == [("mixed_model_trace", thex(2))]


def test_trace_multi_source_names_a_trace_built_from_files_of_two_sources(db):
    landing(db.conn, "other", "2024-02-17T05:00", 0)
    landing(db.conn, "traffic", "2024-02-17T05:00", 1)
    landing(db.conn, "traffic", "2024-02-17T05:00", 2)
    trace(db.conn, 1, first_file_id=2, last_file_id=3)
    assert rows_of(db, "trace_multi_source") == []
    trace(db.conn, 2, source="other", first_file_id=1, last_file_id=2)
    got = rows_of(db, "trace_multi_source")
    assert [(r["rule_id"], r["trace_id"], r["source"]) for r in got] == [
        ("trace_multi_source", thex(2), "other")
    ]


def test_trace_too_long_passes_at_exactly_one_hour(db):
    trace(db.conn, 1, end_at=T0 + timedelta(hours=1))
    assert rows_of(db, "trace_too_long") == []
    trace(db.conn, 2, end_at=T0 + timedelta(hours=1, seconds=1))
    got = rows_of(db, "trace_too_long")
    assert [(r["rule_id"], r["trace_id"]) for r in got] == [("trace_too_long", thex(2))]


def lake_file(dirs, rel):
    target = dirs.lake / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"x")


def test_landing_orphans_passes_when_manifest_and_lake_agree_and_ignores_tmp_files(db, dirs):
    lake_file(dirs, "spans/source=traffic/a.parquet")
    landing(db.conn, "traffic", "2024-02-17T05:00", 1, path="spans/source=traffic/a.parquet")
    lake_file(dirs, "spans/source=traffic/b.parquet.tmp")
    assert rows_of(db, "landing_orphans") == []


def test_landing_orphans_flags_a_manifest_row_without_a_file_and_a_file_without_a_row(db, dirs):
    lake_file(dirs, "spans/source=traffic/a.parquet")
    landing(db.conn, "traffic", "2024-02-17T05:00", 1, path="spans/source=traffic/a.parquet")
    landing(db.conn, "traffic", "2024-02-17T06:00", 2, path="spans/source=traffic/gone.parquet")
    lake_file(dirs, "spans/source=traffic/stray.parquet")
    got = rows_of(db, "landing_orphans")
    assert sorted((r["rule_id"], r["path"]) for r in got) == [
        ("file_not_in_manifest", "spans/source=traffic/stray.parquet"),
        ("manifest_file_missing", "spans/source=traffic/gone.parquet"),
    ]


def test_landing_orphans_skips_without_a_lake(db, monkeypatch):
    monkeypatch.delenv("LTW_LAKE", raising=False)
    monkeypatch.delenv("LTW_PAYLOADS", raising=False)
    with pytest.raises(Skip, match="LTW_LAKE"):
        rows_of(db, "landing_orphans")
