from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from scripts.drills.devenv import ADMIN_DSN, APP_PASSWORD

from telemetry import modeler

psycopg = pytest.importorskip("psycopg")
sql = psycopg.sql
make_conninfo = psycopg.conninfo.make_conninfo

pytestmark = pytest.mark.integration

MIGRATIONS = sorted((Path(__file__).parents[2] / "sql/migrations").glob("*.sql"))

SCHEMA = pa.schema(
    [
        ("stream_offset", pa.int64()),
        ("trace_id", pa.binary(16)),
        ("span_id", pa.binary(8)),
        ("parent_span_id", pa.binary(8)),
        ("name", pa.string()),
        ("kind", pa.int8()),
        ("start_ns", pa.int64()),
        ("end_ns", pa.int64()),
        ("status_code", pa.int8()),
        ("source", pa.string()),
        ("replay_run", pa.string()),
        ("schema_url", pa.string()),
        ("operation", pa.string()),
        ("provider", pa.string()),
        ("request_model", pa.string()),
        ("response_model", pa.string()),
        ("response_id", pa.string()),
        ("input_tokens", pa.int64()),
        ("output_tokens", pa.int64()),
        ("cache_read_tokens", pa.int64()),
        ("cache_write_tokens", pa.int64()),
        ("conversation_id", pa.string()),
        ("feature", pa.string()),
        ("tenant", pa.string()),
        ("prompt_version", pa.string()),
        ("turn_index", pa.int32()),
        ("language", pa.string()),
        ("toxic", pa.bool_()),
        ("redacted", pa.bool_()),
        ("usage_source", pa.string()),
        ("payload_kept", pa.bool_()),
        ("content_bytes", pa.int64()),
        ("attrs_json", pa.string()),
    ]
)
HAIKU = "claude-haiku-5-5"
GPT4 = "gpt-4-1106-preview"
AGENT = dict(feature="ltw-assistant-demo", tenant="local", prompt_version="v1")
REPLAY = dict(feature="wildchat-gpt4", tenant="Russia", prompt_version="wildchat-unknown")


def ts(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


def ns(text: str) -> int:
    return int(ts(text).timestamp()) * 10**9


def tid(n: int) -> bytes:
    return n.to_bytes(16, "big")


def span(trace: int, sid: int, parent: int | None, name: str, start: str, secs: int = 1, **kw):
    row = dict.fromkeys(SCHEMA.names)
    row.update(
        trace_id=tid(trace),
        span_id=sid.to_bytes(8, "big"),
        name=name,
        kind=1,
        parent_span_id=None if parent is None else parent.to_bytes(8, "big"),
        start_ns=ns(start),
        end_ns=ns(start) + secs * 10**9,
        status_code=0,
        schema_url="https://opentelemetry.io/schemas/semconv-genai-dev/0.1.0-dev",
        payload_kept=False,
        content_bytes=0,
        attrs_json="{}",
    )
    row.update(kw)
    return row


def chat(trace, sid, parent, start, model, provider, inp, out, **kw):
    return span(
        trace,
        sid,
        parent,
        f"chat {model}",
        start,
        operation="chat",
        provider=provider,
        request_model=model,
        response_model=model,
        input_tokens=inp,
        output_tokens=out,
        usage_source="provider",
        **kw,
    )


@pytest.fixture
def db():
    name = f"ltw_m16_{uuid4().hex[:10]}"
    with psycopg.connect(ADMIN_DSN, autocommit=True, connect_timeout=3) as admin:
        admin.execute(sql.SQL("create database {}").format(sql.Identifier(name)))
        try:
            with psycopg.connect(make_conninfo(ADMIN_DSN, dbname=name), autocommit=True) as conn:
                for migration in MIGRATIONS:
                    conn.execute(migration.read_text())
                conn.execute(
                    "insert into ref.price (provider, model, min_prompt_tokens, valid_from,"
                    " input_per_mtok, output_per_mtok, cache_read_per_mtok, cache_write_per_mtok,"
                    " drill, source_card, source_url, observed_on) values"
                    " ('openai', %s, 0, '2023-11-06Z', 10, 30, null, null, false, 'oa-5', 'u', %s),"
                    " ('anthropic', %s, 0, '2026-12-14Z', 0.1, 0.5, 0.01, 0.125, false, 'cl-4',"
                    " 'u', %s)",
                    (GPT4, date(2026, 12, 14), HAIKU, date(2026, 12, 14)),
                )
                app = make_conninfo(ADMIN_DSN, dbname=name, user="ltw_app", password=APP_PASSWORD)
                yield conn, app
        finally:
            admin.execute(sql.SQL("drop database {} with (force)").format(sql.Identifier(name)))


@pytest.fixture
def lake(tmp_path):
    return tmp_path


def land(
    conn, lake: Path, source: str, hour: str, offset: int, rows, wm: str, eor: str | None = None
):
    for row in rows:
        row["stream_offset"], row["source"] = offset, source
    h = ts(hour)
    name = f"otlp_spans-{offset:015d}-{offset:015d}.parquet"
    rel = f"spans/source={source}/event_date={h:%Y-%m-%d}/hour={h:%H}/{name}"
    (lake / rel).parent.mkdir(parents=True, exist_ok=True)
    table = pa.Table.from_pylist(rows, schema=SCHEMA)
    pq.write_table(table, lake / rel, compression="zstd")
    conn.execute(
        "insert into ops.landing_file (kind, source, stream, first_offset, last_offset, event_hour,"
        " path, rows, bytes, wm_end_ns, eor_ns) values ('spans', %s, 'otlp_spans', %s, %s, %s, %s,"
        " %s, %s, %s, %s)",
        (
            source,
            offset,
            offset,
            h,
            rel,
            len(rows),
            (lake / rel).stat().st_size,
            ns(wm),
            None if eor is None else ns(eor),
        ),
    )


def run(monkeypatch, app: str, lake: Path, *args: str, drill: bool = False) -> None:
    monkeypatch.setenv("PG_DSN", app)
    monkeypatch.setenv("LTW_LAKE", str(lake))
    monkeypatch.setenv("LTW_PRICE_DRILL", "1" if drill else "0")
    assert modeler.main(["--once", *args]) == 0


def traces(conn) -> dict:
    cur = conn.execute(
        "select trace_id, hour, start_at, n_calls, orphan_spans, cost_usd, drill_priced, revision,"
        " model from mart.trace order by trace_id"
    )
    return {int.from_bytes(r[0], "big"): r[1:] for r in cur.fetchall()}


def hourly(conn) -> list:
    return conn.execute(
        "select hour, source, feature, model, traces, calls, cost_usd from mart.cost_hourly"
        " order by hour, source, feature, model"
    ).fetchall()


def test_late_root_and_child_restate_the_trace_and_both_hours(db, lake, monkeypatch):
    conn, app = db
    land(
        conn,
        lake,
        "assistant",
        "2026-12-15T11:00",
        10,
        [
            chat(
                1,
                2,
                1,
                "2026-12-15T11:00:05",
                HAIKU,
                "anthropic",
                1000,
                200,
                cache_read_tokens=600,
                **AGENT,
            )
        ],
        wm="2026-12-15T11:05",
    )
    run(monkeypatch, app, lake)
    hour10, hour11 = ts("2026-12-15T10:00"), ts("2026-12-15T11:00")
    assert traces(conn)[1][:5] == (hour11, ts("2026-12-15T11:00:05"), 1, 1, Decimal("0.000146"))
    assert hourly(conn) == [
        (hour11, "assistant", AGENT["feature"], HAIKU, 1, 1, Decimal("0.000146"))
    ]

    land(
        conn,
        lake,
        "assistant",
        "2026-12-15T10:00",
        20,
        [span(1, 1, None, "invoke_agent ltw-assistant", "2026-12-15T10:59:50", 50, **AGENT)],
        wm="2026-12-15T11:10",
    )
    land(
        conn,
        lake,
        "assistant",
        "2026-12-15T11:00",
        20,
        [
            chat(
                1,
                3,
                1,
                "2026-12-15T11:00:30",
                HAIKU,
                "anthropic",
                500,
                100,
                cache_write_tokens=100,
                **AGENT,
            )
        ],
        wm="2026-12-15T11:10",
    )
    run(monkeypatch, app, lake)
    row = traces(conn)[1]
    assert (row[0], row[2], row[3], row[4], row[6]) == (hour10, 2, 0, Decimal("0.0002485"), 2)
    assert hourly(conn) == [
        (hour10, "assistant", AGENT["feature"], HAIKU, 1, 2, Decimal("0.0002485"))
    ]


def test_open_trace_closes_on_a_later_pass_without_new_spans(db, lake, monkeypatch):
    conn, app = db
    turn = "2024-02-17T05:58:30"
    land(
        conn,
        lake,
        "traffic",
        "2024-02-17T05:00",
        1,
        [
            span(5, 1, None, "chat_turn", turn, **REPLAY),
            chat(5, 2, 1, turn, GPT4, "openai", 105, 46, **REPLAY),
        ],
        wm="2024-02-17T05:58:31",
    )
    land(
        conn,
        lake,
        "traffic",
        "2024-02-17T06:00",
        2,
        [span(6, 1, None, "chat_turn", "2024-02-17T06:00:00", **REPLAY)],
        wm="2024-02-17T06:00:30",
    )
    run(monkeypatch, app, lake)
    assert traces(conn) == {}
    land(
        conn,
        lake,
        "traffic",
        "2024-02-17T06:00",
        3,
        [span(7, 1, None, "chat_turn", "2024-02-17T06:10:00", **REPLAY)],
        wm="2024-02-17T06:10",
    )
    run(monkeypatch, app, lake)
    assert set(traces(conn)) == {5, 6}


def test_drill_price_only_in_the_drill_reprice(db, lake, monkeypatch):
    conn, app = db
    conn.execute(
        "insert into ref.price (provider, model, min_prompt_tokens, valid_from, input_per_mtok,"
        " output_per_mtok, drill, source_card, source_url, observed_on) values"
        " ('openai', %s, 0, '2024-02-15Z', 9, 27, true, 'drill', 'u', '2026-12-14')",
        (GPT4,),
    )
    for n, (hour, start) in enumerate(
        [("2024-02-14T23:00", "2024-02-14T23:59:59"), ("2024-02-15T00:00", "2024-02-15T00:00:00")]
    ):
        land(
            conn,
            lake,
            "traffic",
            hour,
            n,
            [
                span(n + 1, 1, None, "chat_turn", start, **REPLAY),
                chat(n + 1, 2, 1, start, GPT4, "openai", 1000, 100, **REPLAY),
            ],
            wm="2024-02-15T01:00",
        )
    window = ("--reprice", "--from", "2024-02-01T00:00:00Z", "--to", "2024-03-01T00:00:00Z")

    run(monkeypatch, app, lake, drill=True)
    assert [t[4:6] for t in traces(conn).values()] == [(Decimal("0.013"), False)] * 2
    run(monkeypatch, app, lake, *window, drill=True)
    assert [t[4:7] for t in traces(conn).values()] == [
        (Decimal("0.013"), False, 1),
        (Decimal("0.0117"), True, 2),
    ]
    assert hourly(conn)[1][-1] == Decimal("0.0117")
    run(monkeypatch, app, lake, *window)
    assert [t[4:7] for t in traces(conn).values()] == [
        (Decimal("0.013"), False, 1),
        (Decimal("0.013"), False, 3),
    ]
    assert hourly(conn)[1][-1] == Decimal("0.013")


def test_orphan_tool_trace_is_counted_and_stays_out_of_cost_hourly(db, lake, monkeypatch):
    conn, app = db
    land(
        conn,
        lake,
        "assistant",
        "2026-12-15T12:00",
        1,
        [
            span(8, 1, None, "invoke_agent ltw-assistant", "2026-12-15T12:00:00", 5, **AGENT),
            chat(8, 2, 1, "2026-12-15T12:00:01", HAIKU, "anthropic", 500, 100, **AGENT),
            span(
                9,
                7,
                None,
                "execute_tool get_weather",
                "2026-12-15T12:00:02",
                operation="execute_tool",
            ),
            span(10, 1, None, "ltw.end_of_run", "2026-12-15T12:00:09", 0),
        ],
        wm="2026-12-15T12:00:09",
        eor="2026-12-15T12:00:09",
    )
    run(monkeypatch, app, lake)
    rows = traces(conn)
    assert set(rows) == {8, 9}
    assert (rows[9][2], rows[9][3], rows[9][4], rows[9][7]) == (0, 1, Decimal(0), "unknown")
    assert hourly(conn) == [
        (ts("2026-12-15T12:00"), "assistant", AGENT["feature"], HAIKU, 1, 1, Decimal("0.0001"))
    ]


def test_rerun_of_a_pass_over_the_same_files_changes_no_row(db, lake, monkeypatch):
    conn, app = db
    land(
        conn,
        lake,
        "traffic",
        "2024-02-17T05:00",
        1,
        [
            span(5, 1, None, "chat_turn", "2024-02-17T05:43:11", **REPLAY),
            chat(5, 2, 1, "2024-02-17T05:43:11", GPT4, "openai", 105, 46, **REPLAY),
            chat(5, 2, 1, "2024-02-17T05:43:11", GPT4, "openai", 105, 46, **REPLAY),
        ],
        wm="2024-02-17T06:00",
    )
    land(
        conn,
        lake,
        "traffic",
        "2024-02-17T05:00",
        2,
        [chat(5, 2, 1, "2024-02-17T05:43:11", GPT4, "openai", 105, 46, **REPLAY)],
        wm="2024-02-17T06:00",
    )
    run(monkeypatch, app, lake)
    full = "select * from mart.trace order by trace_id"
    before = (conn.execute(full).fetchall(), hourly(conn))
    conn.execute("delete from ops.job_watermark")
    run(monkeypatch, app, lake)
    run(monkeypatch, app, lake)
    assert (conn.execute(full).fetchall(), hourly(conn)) == before
    assert traces(conn)[5][3:7] == (0, Decimal("0.002430"), False, 1)


def metrics(conn, *names: str) -> list:
    return conn.execute(
        "select name, value from ops.metric where name = any(%s) order by at, name", (list(names),)
    ).fetchall()


def test_bad_usage_call_is_unpriced_counted_and_the_pass_completes(db, lake, monkeypatch):
    conn, app = db
    start = "2026-12-15T12:00:00"
    land(
        conn,
        lake,
        "assistant",
        "2026-12-15T12:00",
        1,
        [
            span(11, 1, None, "invoke_agent ltw-assistant", start, 5, **AGENT),
            chat(11, 2, 1, start, HAIKU, "anthropic", 500, 100, **AGENT),
            chat(11, 3, 1, start, HAIKU, "anthropic", 100, 10, **AGENT)
            | dict(cache_read_tokens=500, cache_write_tokens=200),
        ],
        wm="2026-12-15T13:00",
    )
    run(monkeypatch, app, lake)
    assert conn.execute("select cost_usd, unpriced_calls, n_calls from mart.trace").fetchall() == [
        (Decimal("0.0001"), 1, 2)
    ]
    assert metrics(conn, "bad_usage_calls") == [("bad_usage_calls", 1.0)]


def test_a_count_above_int4_is_bad_usage_and_the_pass_completes(db, lake, monkeypatch):
    conn, app = db
    start = "2026-12-15T12:00:00"
    land(
        conn,
        lake,
        "assistant",
        "2026-12-15T12:00",
        1,
        [
            span(12, 1, None, "invoke_agent ltw-assistant", start, 5, **AGENT),
            chat(12, 2, 1, start, HAIKU, "anthropic", 500, 100, **AGENT),
            chat(12, 3, 1, start, HAIKU, "anthropic", 100, 2**31, **AGENT),
        ],
        wm="2026-12-15T13:00",
    )
    run(monkeypatch, app, lake)
    row = "select cost_usd, unpriced_calls, n_calls, max_call_output_tokens from mart.trace"
    assert conn.execute(row).fetchall() == [(Decimal("0.0001"), 1, 2, 100)]
    assert metrics(conn, "bad_usage_calls") == [("bad_usage_calls", 1.0)]


def test_reprice_touches_only_its_window_and_keeps_every_watermark(db, lake, monkeypatch):
    conn, app = db
    conn.execute(
        "insert into ref.price (provider, model, min_prompt_tokens, valid_from, input_per_mtok,"
        " output_per_mtok, drill, source_card, source_url, observed_on) values"
        " ('openai', %s, 0, '2024-02-15Z', 9, 27, true, 'drill', 'u', '2026-12-14')",
        (GPT4,),
    )
    for n, day in ((1, "2024-02-15"), (2, "2024-03-05")):
        land(
            conn,
            lake,
            "traffic",
            f"{day}T00:00",
            n,
            [
                span(n, 1, None, "chat_turn", f"{day}T00:00:00", **REPLAY),
                chat(n, 2, 1, f"{day}T00:00:00", GPT4, "openai", 1000, 100, **REPLAY),
            ],
            wm=f"{day}T01:00",
        )
        if n == 1:
            run(monkeypatch, app, lake)
            marks = conn.execute("select job, value from ops.job_watermark order by job").fetchall()
    late = chat(1, 3, 1, "2024-02-15T00:00:30", GPT4, "openai", 1000, 100, **REPLAY)
    land(conn, lake, "traffic", "2024-02-15T00:00", 3, [late], wm="2024-03-05T01:00")
    window = ("--reprice", "--from", "2024-02-01T00:00:00Z", "--to", "2024-03-01T00:00:00Z")
    run(monkeypatch, app, lake, *window, drill=True)
    assert {k: (v[2], v[4], v[5]) for k, v in traces(conn).items()} == {
        1: (1, Decimal("0.0117"), True)
    }
    assert conn.execute("select job, value from ops.job_watermark order by job").fetchall() == marks
    run(monkeypatch, app, lake)
    assert {k: (v[2], v[4], v[5]) for k, v in traces(conn).items()} == {
        1: (2, Decimal("0.026"), False),
        2: (1, Decimal("0.013"), False),
    }


def test_trace_counters_count_only_traces_written_in_the_pass(db, lake, monkeypatch):
    conn, app = db
    at = "2024-02-17T05:43:11"
    land(
        conn,
        lake,
        "traffic",
        "2024-02-17T05:00",
        1,
        [
            span(5, 1, None, "chat_turn", at, **REPLAY),
            chat(5, 2, 1, at, GPT4, "openai", 105, 46, **REPLAY),
            chat(5, 2, 1, at, GPT4, "openai", 105, 47, **REPLAY),
            chat(5, 3, 1, at, GPT4, "openai", None, None, **REPLAY),
        ],
        wm="2024-02-17T06:00",
    )
    run(monkeypatch, app, lake)
    conn.execute("delete from ops.job_watermark")
    run(monkeypatch, app, lake)
    assert metrics(conn, "span_conflicts", "calls_without_usage") == [
        ("calls_without_usage", 1.0),
        ("span_conflicts", 1.0),
        ("calls_without_usage", 0.0),
        ("span_conflicts", 0.0),
    ]


def test_second_modeler_refuses_while_the_lock_is_held(db, lake, monkeypatch):
    conn, app = db
    conn.execute("select pg_advisory_lock(hashtext('modeler'))")
    monkeypatch.setenv("PG_DSN", app)
    monkeypatch.setenv("LTW_LAKE", str(lake))
    assert modeler.main(["--once"]) == 4
    conn.execute("select pg_advisory_unlock(hashtext('modeler'))")
    assert modeler.main(["--once"]) == 0


def test_lost_connection_retries_with_backoff_and_retakes_the_lock(db, lake, monkeypatch):
    conn, app = db
    real, slept = modeler.run_pass, []

    def drops_once(c, *args):
        if not slept:
            raise psycopg.OperationalError("server closed the connection unexpectedly")
        held = (
            "select count(*) from pg_locks where locktype = 'advisory' and pid = pg_backend_pid()"
        )
        assert c.execute(held).fetchone() == (1,)
        return real(c, *args)

    monkeypatch.setattr(modeler, "run_pass", drops_once)
    monkeypatch.setattr(modeler, "sleep", slept.append, raising=False)
    run(monkeypatch, app, lake)
    assert slept == [1]
    mine = "select count(*) from pg_locks where locktype = 'advisory'"
    mine += " and database = (select oid from pg_database where datname = current_database())"
    assert conn.execute(mine).fetchone() == (0,)


def test_failure_in_the_hourly_upsert_rolls_back_the_whole_pass(db, lake, monkeypatch):
    conn, app = db
    conn.execute(
        "create function public.boom() returns trigger language plpgsql as"
        " $$ begin if new.feature = 'boom' then raise exception 'boom'; end if; return new; end $$"
    )
    conn.execute(
        "create trigger boom before insert or update on mart.cost_hourly"
        " for each row execute function public.boom()"
    )
    at = "2024-02-17T05:43:11"
    land(
        conn,
        lake,
        "traffic",
        "2024-02-17T05:00",
        1,
        [
            span(1, 1, None, "chat_turn", at, **REPLAY),
            chat(1, 2, 1, at, GPT4, "openai", 105, 46, **REPLAY),
            span(2, 1, None, "chat_turn", at, **REPLAY | {"feature": "boom"}),
            chat(2, 2, 1, at, GPT4, "openai", 105, 46, **REPLAY | {"feature": "boom"}),
        ],
        wm="2024-02-17T06:00",
    )
    with psycopg.connect(app, autocommit=True) as c, pytest.raises(psycopg.errors.RaiseException):
        modeler.run_pass(c, lake)
    for table in ("mart.trace", "mart.cost_hourly", "ops.job_watermark", "ops.metric"):
        count = sql.SQL("select count(*) from {}").format(sql.Identifier(*table.split(".")))
        assert conn.execute(count).fetchone() == (0,)
    conn.execute("drop trigger boom on mart.cost_hourly")
    run(monkeypatch, app, lake)
    assert set(traces(conn)) == {1, 2}
