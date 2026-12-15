import contextlib
import subprocess
import threading
from datetime import date
from decimal import Decimal as D
from types import SimpleNamespace

import psycopg
import pytest
from scripts.drills import common, devenv, lander_crash, late_child, price

from telemetry import otlp, rmq


class Row:
    def __init__(self, row):
        self.row = row

    def fetchone(self):
        return self.row


class Recorder:
    def __init__(self, answers):
        self.answers, self.params = answers, {}

    def execute(self, query, params=None):
        for key, row in self.answers.items():
            if key in query:
                self.params[key] = params
                return Row(row)
        raise AssertionError(f"unrouted query: {query[:70]}")


def test_late_child_reads_the_hour_under_the_source_the_lander_files_its_service_name_in(
    monkeypatch, tmp_path
):
    conn = Recorder(
        {
            "from mart.trace": (2, 2, D("0.0003"), "h"),
            "ops.metric": (0,),
            "mart.cost_hourly": (2,),
        }
    )
    monkeypatch.setattr(late_child, "dev_conn", lambda: contextlib.nullcontext(conn))

    def produce(log, new_producer, t0_ns, wait_closed):
        log.write_text(
            '{"trace_id": "aa", "usage": {"input_tokens": 1000, "output_tokens": 100}}\n'
        )
        return "aa"

    monkeypatch.setattr(late_child, "produce", produce)
    late_child.run(SimpleNamespace(log=str(tmp_path / "u.jsonl"), settle=0))
    assert late_child.SOURCE not in otlp.SOURCES
    assert conn.params["mart.cost_hourly"] == ("other", "h")


GPT4 = "gpt-4-1106-preview"


def price_events(monkeypatch, args, fail_at=None):
    events = []
    rows = [(date(2024, 2, 15), GPT4, 10**6, 10**6, D("40"))]
    conn = SimpleNamespace(execute=lambda q, p=None: SimpleNamespace(fetchall=lambda: rows))
    monkeypatch.setattr(price, "dev_conn", lambda: contextlib.nullcontext(conn))
    monkeypatch.setattr(price, "drill_priced", lambda c: 0)
    monkeypatch.setattr(price, "docker", lambda *a: events.append(("docker", *a)), raising=False)

    def run(cmd, **kw):
        events.append(("run", cmd[-1], kw.get("env", {}).get("LTW_PRICE_DRILL")))
        if fail_at == len(events):
            raise subprocess.CalledProcessError(4, cmd)

    monkeypatch.setattr(price.subprocess, "run", run)
    return events


def test_price_stops_the_modeler_loop_before_every_reprice_and_starts_it_after_the_undo(
    monkeypatch,
):
    events = price_events(monkeypatch, SimpleNamespace(reprice=False))
    price.run(SimpleNamespace(reprice=False))
    stop, start = ("docker", "stop", "ltw-modeler"), ("docker", "start", "ltw-modeler")
    assert events == [
        stop,
        ("run", "scripts.drill_price", None),
        ("run", "2024-03-01", "1"),
        ("run", "2024-03-01", "0"),
        start,
    ]


def test_price_starts_the_modeler_again_when_the_drill_reprice_fails(monkeypatch):
    events = price_events(monkeypatch, SimpleNamespace(reprice=False), fail_at=3)
    with contextlib.suppress(subprocess.CalledProcessError):
        price.run(SimpleNamespace(reprice=False))
    assert events[0] == ("docker", "stop", "ltw-modeler")
    assert events[-1] == ("docker", "start", "ltw-modeler")
    assert ("run", "2024-03-01", "0") in events


def test_price_undo_flag_also_runs_with_the_modeler_stopped(monkeypatch):
    events = price_events(monkeypatch, SimpleNamespace(reprice=True))
    price.run(SimpleNamespace(reprice=True))
    assert events == [
        ("docker", "stop", "ltw-modeler"),
        ("run", "2024-03-01", "0"),
        ("docker", "start", "ltw-modeler"),
    ]


class Session:
    def __init__(self, router):
        self.router = router

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, query, params=None):
        return Row(self.router(query))


def test_the_replay_drill_reconnects_through_a_postgres_that_is_still_starting(monkeypatch):
    attempts = []

    def connect(dsn, **kw):
        attempts.append(dsn)
        if len(attempts) in (2, 3):
            raise psycopg.OperationalError("server closed the connection unexpectedly")
        row = (0, D(0)) if len(attempts) == 1 else (5, D("0.5"))
        return Session(lambda q: row)

    monkeypatch.setattr(psycopg, "connect", connect)
    monkeypatch.setenv("PG_DSN", "postgresql://x/ltw")
    monkeypatch.setattr(common.time, "sleep", lambda s: None)
    monkeypatch.setattr(common, "during_replay", lambda *a: common.Replay(5, 0, True, None))
    monkeypatch.setattr(common, "backlog", lambda conn: 0)
    args = SimpleNamespace(day="2024-03-10", after=1, hold=None, settle=1)
    rep, base, traces, lag, cost = common.replay_drill(args, None, None, 7)
    assert (base, traces, lag, len(attempts)) == (0, 5, 0, 4)


def test_the_readiness_wait_is_bounded(monkeypatch):
    attempts = []

    def connect(dsn, **kw):
        attempts.append(dsn)
        if len(attempts) > 1:
            raise psycopg.OperationalError("starting up")
        return Session(lambda q: (0, D(0)))

    monkeypatch.setattr(psycopg, "connect", connect)
    monkeypatch.setenv("PG_DSN", "postgresql://x/ltw")
    clock = iter(range(0, 10_000, 5))
    monkeypatch.setattr(common.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(common.time, "sleep", lambda s: None)
    monkeypatch.setattr(common, "during_replay", lambda *a: common.Replay(5, 0, True, None))
    with pytest.raises(psycopg.OperationalError):
        common.replay_drill(SimpleNamespace(day="d", after=1, hold=None, settle=1), None, None, 7)
    assert 1 < len(attempts) < 100


def test_backlog_reaches_the_broker_through_the_devenv_default_when_the_env_is_unset(
    monkeypatch,
):
    urls = []

    class FakeStream:
        def __init__(self, url):
            urls.append(url)

        def tail_offset(self, name):
            return 10

        def close(self):
            pass

    monkeypatch.delenv("LTW_AMQP_URL", raising=False)
    monkeypatch.setattr(rmq, "Stream", FakeStream)
    conn = Session(lambda q: (4,))
    assert common.backlog(conn) == 6
    assert urls == [devenv.AMQP]


def kill_harness(monkeypatch, lake):
    seen = []
    monkeypatch.setenv("LTW_LAKE", str(lake))
    monkeypatch.setattr(
        lander_crash, "docker", lambda *a: seen.append((a, len(list(lake.rglob("*.tmp")))))
    )
    monkeypatch.setattr(lander_crash, "dev_conn", lambda: contextlib.nullcontext("conn"))
    monkeypatch.setattr(lander_crash, "left_by_the_kill", lambda conn: (1, [], []))
    return seen


def test_the_lander_kill_waits_for_a_tmp_file_and_then_sends_sigkill(monkeypatch, tmp_path):
    (tmp_path / "spans").mkdir()
    seen = kill_harness(monkeypatch, tmp_path)
    timer = threading.Timer(0.15, (tmp_path / "spans" / "a.parquet.1.tmp").write_bytes, [b"x"])
    timer.start()
    lander_crash.kill()
    timer.join()
    assert seen == [(("kill", "-s", "KILL", "ltw-lander"), 1)]


def test_the_lander_kill_waits_a_bounded_time_and_kills_anyway(monkeypatch, tmp_path):
    seen = kill_harness(monkeypatch, tmp_path)
    monkeypatch.setattr(lander_crash, "KILL_WAIT_S", 0.1, raising=False)
    assert lander_crash.kill() == (1, [], [])
    assert seen == [(("kill", "-s", "KILL", "ltw-lander"), 0)]


def test_price_reprice_gets_the_devenv_dsn_when_pg_dsn_is_unset_and_keeps_a_set_one(monkeypatch):
    seen = []
    monkeypatch.setattr(price.subprocess, "run", lambda cmd, **kw: seen.append(kw["env"]["PG_DSN"]))
    monkeypatch.delenv("PG_DSN", raising=False)
    price.modeler()
    monkeypatch.setenv("PG_DSN", "postgresql://set-by-caller")
    price.modeler()
    assert seen == [devenv.app_dsn("ltw"), "postgresql://set-by-caller"]
