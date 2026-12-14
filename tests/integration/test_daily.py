import hashlib
import json
import os
import subprocess
import time
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from tests.integration import test_modeler
from tests.integration.test_modeler import (
    AGENT,
    GPT4,
    HAIKU,
    REPLAY,
    chat,
    land,
    span,
    ts,
)
from tests.integration.test_modeler import run as run_modeler

from telemetry import daily

pytestmark = pytest.mark.integration
db = test_modeler.db

COMPOSE = Path(__file__).parents[2] / "compose.yaml"
DAY = date(2024, 2, 17)
ARGS = ["--day", "2024-02-17", "--source", "traffic"]
NO_MINT = dict(cache_read_tokens=None)
PRICES = [
    dict(
        price_id=1,
        provider="openai",
        model=GPT4,
        min_prompt_tokens=0,
        valid_from="2023-11-06T00:00:00Z",
        valid_to=None,
        input_per_mtok="10.000000",
        output_per_mtok="30.000000",
        cache_read_per_mtok=None,
        cache_write_per_mtok=None,
    ),
    dict(
        price_id=2,
        provider="anthropic",
        model=HAIKU,
        min_prompt_tokens=0,
        valid_from="2026-12-14T00:00:00Z",
        valid_to=None,
        input_per_mtok="0.100000",
        output_per_mtok="0.500000",
        cache_read_per_mtok="0.010000",
        cache_write_per_mtok="0.125000",
    ),
    dict(
        price_id=3,
        provider="anthropic",
        model=HAIKU,
        min_prompt_tokens=0,
        valid_from="2024-01-01T00:00:00Z",
        valid_to="2026-12-14T00:00:00Z",
        input_per_mtok="0.100000",
        output_per_mtok="0.500000",
        cache_read_per_mtok="0.010000",
        cache_write_per_mtok="0.125000",
    ),
]
PRICE_HASH = hashlib.sha256(
    json.dumps(PRICES, sort_keys=True, separators=(",", ":")).encode()
).hexdigest()[:12]


def utc_if_time(v):
    return v.replace(tzinfo=UTC) if isinstance(v, datetime) else v


def gold_rows(gold: Path) -> list:
    rows = pq.read_table(gold, partitioning=None).to_pylist()
    return sorted(rows, key=lambda r: (r["trace_id"], r["span_id"]))


def root(trace, sid, name, start, secs, attrs):
    return span(trace, sid, None, name, start, secs, **attrs)


def seed_prices(conn):
    conn.execute(
        "insert into ref.price (provider, model, min_prompt_tokens, valid_from, input_per_mtok,"
        " output_per_mtok, cache_read_per_mtok, cache_write_per_mtok, drill, source_card,"
        " source_url, observed_on) values ('anthropic', %s, 0, '2024-01-01Z', 0.1, 0.5, 0.01,"
        " 0.125, false, 'cl-4', 'u', '2026-12-14')",
        (HAIKU,),
    )
    conn.execute(
        "insert into ref.price (provider, model, min_prompt_tokens, valid_from, input_per_mtok,"
        " output_per_mtok, drill, source_card, source_url, observed_on) values"
        " ('openai', %s, 0, '2024-02-17T00:30Z', 99, 99, true, 'drill', 'u', '2026-12-14')",
        (GPT4,),
    )


def fixture_lake(conn, lake: Path) -> None:
    def gpt(trace, sid, start, i, o, **kw):
        return chat(trace, sid, 1, start, GPT4, "openai", i, o, **REPLAY, **kw)

    land(
        conn,
        lake,
        "traffic",
        "2024-02-16T20:00",
        5,
        [
            root(9, 1, "chat_turn", "2024-02-16T20:05:00", 2, REPLAY),
            gpt(9, 2, "2024-02-16T20:05:01", 10, 10),
        ],
        wm="2024-02-16T20:10",
    )
    land(
        conn,
        lake,
        "traffic",
        "2024-02-16T23:00",
        10,
        [
            root(2, 1, "chat_turn", "2024-02-16T23:59:50", 15, REPLAY),
        ],
        wm="2024-02-17T00:01",
    )
    land(
        conn,
        lake,
        "traffic",
        "2024-02-17T00:00",
        20,
        [
            gpt(2, 2, "2024-02-17T00:00:05", 2000, 100),
            root(1, 1, "chat_turn", "2024-02-17T00:10:00", 2, REPLAY),
            gpt(1, 2, "2024-02-17T00:10:01", 1000, 200),
            span(3, 1, None, "execute_tool x", "2024-02-17T00:15:00", operation="execute_tool"),
            root(4, 1, "invoke_agent ltw-assistant", "2024-02-17T00:20:00", 10, AGENT),
            chat(
                4,
                2,
                1,
                "2024-02-17T00:20:01",
                HAIKU,
                "anthropic",
                1000,
                200,
                cache_read_tokens=600,
                **AGENT,
            ),
            root(5, 1, "chat_turn", "2024-02-17T00:40:00", 3, REPLAY),
            gpt(5, 2, "2024-02-17T00:40:01", 3000, 500),
        ],
        wm="2024-02-17T00:45",
    )
    land(
        conn,
        lake,
        "assistant",
        "2024-02-17T00:00",
        25,
        [
            root(6, 1, "invoke_agent ltw-assistant", "2024-02-17T00:30:00", 5, AGENT),
            chat(6, 2, 1, "2024-02-17T00:30:01", HAIKU, "anthropic", 100, 10, **AGENT),
        ],
        wm="2024-02-17T00:55",
    )
    land(
        conn,
        lake,
        "traffic",
        "2024-02-17T00:00",
        30,
        [
            gpt(1, 2, "2024-02-17T00:10:01", 5000, 200),
        ],
        wm="2024-02-17T00:50",
        eor="2024-02-17T00:50",
    )


def spark_daily(lake: Path, inputs: Path) -> subprocess.CompletedProcess:
    cmd = [
        "docker",
        "compose",
        "-p",
        "ltw",
        "-f",
        str(COMPOSE),
        "--profile",
        "spark",
        "run",
        "--rm",
        "spark",
        "--inputs",
        f"/data/lake/{inputs.relative_to(lake)}",
    ]
    started = time.monotonic()
    proc = subprocess.run(
        cmd,
        env={**os.environ, "LTW_DATA_DIR": str(lake.parent)},
        capture_output=True,
        text=True,
        timeout=900,
    )
    print(proc.stdout, proc.stderr[-6000:], f"wall_s={time.monotonic() - started:.1f}")
    return proc


def test_spark_day_rebuild_matches_hand_values_and_the_hourly_marts(db, tmp_path, monkeypatch):
    import psycopg

    conn, app = db
    lake = tmp_path / "lake"
    seed_prices(conn)
    fixture_lake(conn, lake)
    run_modeler(monkeypatch, app, lake)
    monkeypatch.setenv("PG_DSN", app)
    monkeypatch.setenv("LTW_LAKE", str(lake))

    with psycopg.connect(app, autocommit=True) as c:
        inputs = daily.daily_inputs(c, lake, DAY, "traffic")
    assert inputs == lake / f"_daily/source=traffic/day=2024-02-17/inputs-5-{PRICE_HASH}.json"
    doc = json.loads(inputs.read_text())
    assert [f["file_id"] for f in doc["files"]] == [2, 3, 5]
    assert doc["max_file_id"] == 5
    assert doc["prices"] == PRICES

    assert spark_daily(lake, inputs).returncode == 0

    gold = lake / f"gold/llm_calls/source=traffic/day=2024-02-17/run-5-{PRICE_HASH}"
    assert (gold / "_SUCCESS").exists()
    got = {
        (int.from_bytes(r["trace_id"], "big"), int.from_bytes(r["span_id"], "big")): r
        for r in pq.read_table(gold, partitioning=None).to_pylist()
    }
    want = {
        (1, 2): dict(
            feature="wildchat-gpt4",
            trace_model=GPT4,
            input_tokens=1000,
            output_tokens=200,
            cache_read_tokens=0,
            price_id=1,
            cost_usd=Decimal("0.016"),
            provider="openai",
            request_model=GPT4,
            response_model=GPT4,
            call_start=ts("2024-02-17T00:10:01"),
            trace_start=ts("2024-02-17T00:10:00"),
            hour=ts("2024-02-17T00:00"),
        ),
        (4, 2): dict(
            feature="ltw-assistant-demo",
            trace_model=HAIKU,
            input_tokens=1000,
            output_tokens=200,
            cache_read_tokens=600,
            price_id=3,
            cost_usd=Decimal("0.000146"),
            provider="anthropic",
            request_model=HAIKU,
            response_model=HAIKU,
            call_start=ts("2024-02-17T00:20:01"),
            trace_start=ts("2024-02-17T00:20:00"),
            hour=ts("2024-02-17T00:00"),
        ),
        (5, 2): dict(
            feature="wildchat-gpt4",
            trace_model=GPT4,
            input_tokens=3000,
            output_tokens=500,
            cache_read_tokens=0,
            price_id=1,
            cost_usd=Decimal("0.045"),
            provider="openai",
            request_model=GPT4,
            response_model=GPT4,
            call_start=ts("2024-02-17T00:40:01"),
            trace_start=ts("2024-02-17T00:40:00"),
            hour=ts("2024-02-17T00:00"),
        ),
    }
    assert set(got) == set(want)
    for key, fields in want.items():
        assert {k: utc_if_time(got[key][k]) for k in fields} == fields
        assert got[key]["day"] == DAY and got[key]["source"] == "traffic"
    assert {t for t, _ in got}.isdisjoint({2, 3})
    first = gold_rows(gold)
    assert spark_daily(lake, inputs).returncode == 0
    assert gold_rows(gold) == first

    with psycopg.connect(app, autocommit=True) as c:
        assert daily.load_daily(c, lake, DAY, "traffic", f"5-{PRICE_HASH}") == (2, 0)
        assert daily.load_daily(c, lake, DAY, "traffic", f"5-{PRICE_HASH}") == (0, 0)
        stored = c.execute(
            "select feature, tenant, prompt_version, model, traces, calls, input_tokens,"
            " output_tokens, cache_read_tokens, cache_write_tokens, cost_usd, unpriced_calls,"
            " max_file_id, price_hash from mart.cost_daily where day = '2024-02-17'"
            " and source = 'traffic' order by feature"
        ).fetchall()
        hourly = c.execute(
            "select feature, tenant, prompt_version, model, sum(traces), sum(calls),"
            " sum(input_tokens), sum(output_tokens), sum(cache_read_tokens),"
            " sum(cache_write_tokens), sum(cost_usd), sum(unpriced_calls)"
            " from mart.cost_hourly where source = 'traffic' and hour >= '2024-02-17Z'"
            " and hour < '2024-02-18Z' group by 1, 2, 3, 4 order by 1"
        ).fetchall()
    assert stored == [
        (
            "ltw-assistant-demo",
            "local",
            "v1",
            HAIKU,
            1,
            1,
            1000,
            200,
            600,
            0,
            Decimal("0.000146"),
            0,
            5,
            PRICE_HASH,
        ),
        (
            "wildchat-gpt4",
            "Russia",
            "wildchat-unknown",
            GPT4,
            2,
            2,
            4000,
            700,
            0,
            0,
            Decimal("0.061"),
            0,
            5,
            PRICE_HASH,
        ),
    ]
    assert [r[:12] for r in stored] == hourly


def test_not_complete_day_exits_2(db, tmp_path, monkeypatch):
    conn, app = db
    land(
        conn,
        tmp_path,
        "traffic",
        "2024-02-17T00:00",
        20,
        [
            chat(1, 2, None, "2024-02-17T00:10:01", GPT4, "openai", 10, 10, **REPLAY),
        ],
        wm="2024-02-17T00:50",
    )
    monkeypatch.setenv("PG_DSN", app)
    monkeypatch.setenv("LTW_LAKE", str(tmp_path))
    assert daily.inputs_main(ARGS) == 2
    assert not (tmp_path / "_daily").exists()


def synthetic_gold(lake: Path, run: str, features: list[str]) -> None:
    out = lake / f"gold/llm_calls/source=traffic/day=2024-02-17/run-{run}"
    out.mkdir(parents=True)
    rows = [
        dict(
            trace_id=bytes([i]) * 16,
            span_id=bytes([i]) * 8,
            feature=f,
            tenant="t",
            prompt_version="v",
            trace_model="m",
            input_tokens=10,
            output_tokens=1,
            cache_read_tokens=0,
            cache_write_tokens=0,
            cost_usd=Decimal("0.5"),
        )
        for i, f in enumerate(features, 1)
    ]
    schema = pa.schema(
        [
            ("trace_id", pa.binary(16)),
            ("span_id", pa.binary(8)),
            ("feature", pa.string()),
            ("tenant", pa.string()),
            ("prompt_version", pa.string()),
            ("trace_model", pa.string()),
            ("input_tokens", pa.int64()),
            ("output_tokens", pa.int64()),
            ("cache_read_tokens", pa.int64()),
            ("cache_write_tokens", pa.int64()),
            ("cost_usd", pa.decimal128(38, 12)),
        ]
    )
    pq.write_table(pa.Table.from_pylist(rows, schema=schema), out / "part-0.parquet")
    (out / "_SUCCESS").touch()


def test_load_daily_drops_vanished_groups_and_refuses_an_older_file_set(
    db,
    tmp_path,
    monkeypatch,
):
    import psycopg

    _, app = db
    synthetic_gold(tmp_path, "7-aaaaaaaaaaaa", ["a", "b"])
    synthetic_gold(tmp_path, "8-bbbbbbbbbbbb", ["a"])
    synthetic_gold(tmp_path, "6-cccccccccccc", ["a"])
    day = date(2024, 2, 17)
    with psycopg.connect(app, autocommit=True) as c:
        assert daily.load_daily(c, tmp_path, day, "traffic", "7-aaaaaaaaaaaa") == (2, 0)
        assert daily.load_daily(c, tmp_path, day, "traffic", "8-bbbbbbbbbbbb") == (1, 1)
        assert c.execute(
            "select feature, max_file_id, price_hash from mart.cost_daily"
        ).fetchall() == [("a", 8, "bbbbbbbbbbbb")]
        monkeypatch.setenv("PG_DSN", app)
        monkeypatch.setenv("LTW_LAKE", str(tmp_path))
        assert daily.load_main([*ARGS, "--run", "6-cccccccccccc"]) == 2
        assert c.execute("select max_file_id from mart.cost_daily").fetchall() == [(8,)]


def one_trace_lake(conn, lake: Path, trace: int, start: str) -> None:
    land(
        conn,
        lake,
        "traffic",
        "2024-02-17T00:00",
        20,
        [
            chat(trace, 2, 1, start, GPT4, "openai", 10, 10, **REPLAY),
        ],
        wm="2024-02-17T00:50",
        eor="2024-02-17T00:50",
    )


def inputs_of(app: str, lake: Path, monkeypatch) -> Path:
    import psycopg

    monkeypatch.setenv("PG_DSN", app)
    monkeypatch.setenv("LTW_LAKE", str(lake))
    with psycopg.connect(app, autocommit=True) as c:
        return daily.daily_inputs(c, lake, DAY, "traffic")


def test_spark_fails_loudly_when_the_rows_read_differ_from_the_files_list(
    db, tmp_path, monkeypatch
):
    conn, app = db
    lake = tmp_path / "lake"
    one_trace_lake(conn, lake, 1, "2024-02-17T00:10:01")
    inputs = inputs_of(app, lake, monkeypatch)
    doc = json.loads(inputs.read_text())
    assert [f["rows"] for f in doc["files"]] == [1]
    doc["files"][0]["rows"] = 2
    inputs.write_text(json.dumps(doc))
    assert spark_daily(lake, inputs).returncode != 0
    assert list(lake.glob("gold/**/_SUCCESS")) == []


def test_a_trace_whose_start_is_outside_the_window_is_counted_on_its_first_visible_span(
    db, tmp_path, monkeypatch
):
    conn, app = db
    lake = tmp_path / "lake"
    land(
        conn,
        lake,
        "traffic",
        "2024-02-16T20:00",
        5,
        [
            root(8, 1, "chat_turn", "2024-02-16T20:30:00", 2, REPLAY),
        ],
        wm="2024-02-16T20:40",
    )
    one_trace_lake(conn, lake, 8, "2024-02-17T00:20:01")
    inputs = inputs_of(app, lake, monkeypatch)
    assert [f["file_id"] for f in json.loads(inputs.read_text())["files"]] == [2]
    assert spark_daily(lake, inputs).returncode == 0
    (gold,) = lake.glob("gold/llm_calls/source=traffic/day=2024-02-17/run-*")
    (row,) = gold_rows(gold)
    assert int.from_bytes(row["trace_id"], "big") == 8
    assert utc_if_time(row["trace_start"]) == ts("2024-02-17T00:20:01")


def test_load_daily_refuses_an_empty_rebuild_of_a_stored_day(db, tmp_path, monkeypatch):
    import psycopg

    _, app = db
    synthetic_gold(tmp_path, "7-aaaaaaaaaaaa", ["a"])
    synthetic_gold(tmp_path, "9-dddddddddddd", [])
    monkeypatch.setenv("PG_DSN", app)
    monkeypatch.setenv("LTW_LAKE", str(tmp_path))
    with psycopg.connect(app, autocommit=True) as c:
        assert daily.load_daily(c, tmp_path, DAY, "traffic", "7-aaaaaaaaaaaa") == (1, 0)
        assert daily.load_main([*ARGS, "--run", "9-dddddddddddd"]) == 2
        assert c.execute("select feature, max_file_id from mart.cost_daily").fetchall() == [
            ("a", 7)
        ]


def test_load_daily_rolls_back_every_write_when_a_later_statement_fails(db, tmp_path, monkeypatch):
    import psycopg

    _, app = db
    synthetic_gold(tmp_path, "7-aaaaaaaaaaaa", ["a", "b"])
    synthetic_gold(tmp_path, "8-bbbbbbbbbbbb", ["a"])
    real = daily._sql
    boom = "select 1 / 0 where %(day)s::date is not null and %(source)s::text is not null"
    with psycopg.connect(app, autocommit=True) as c:
        assert daily.load_daily(c, tmp_path, DAY, "traffic", "7-aaaaaaaaaaaa") == (2, 0)
        monkeypatch.setattr(
            daily, "_sql", lambda n: boom if n == "delete_vanished_daily" else real(n)
        )
        with pytest.raises(psycopg.errors.DivisionByZero):
            daily.load_daily(c, tmp_path, DAY, "traffic", "8-bbbbbbbbbbbb")
        assert c.execute(
            "select feature, max_file_id, price_hash from mart.cost_daily order by feature"
        ).fetchall() == [("a", 7, "aaaaaaaaaaaa"), ("b", 7, "aaaaaaaaaaaa")]
