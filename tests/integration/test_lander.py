import contextlib
import os
import subprocess
import uuid
from datetime import timedelta
from pathlib import Path

import psycopg
import pyarrow.parquet as pq
import pytest
from scripts.drills.devenv import ADMIN_USER, AMQP, app_dsn
from scripts.drills.scratch_stream import scratch_stream, stream_name
from tests.unit.telemetry.spans import (
    CHAT_A,
    CHAT_B,
    EOR_B,
    GARBAGE,
    H05,
    MSG_A,
    MSG_B,
    ROOT_A,
    TRACE_A,
    request,
    span,
)

from telemetry import lander, landing, ledger, pii
from telemetry.rmq import Delivery, Stream

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]
PATS = pii.patterns(ROOT / "collector/config.yaml")
ALERTS = "select check_id, severity, subject from ops.alert"
LEDGER = (
    "select first_offset, last_offset, n_in, n_out, n_dlq, spans_decoded, spans_landed,"
    " spans_dup, spans_invalid from ops.stream_commit where consumer_id = 'lander'"
    " order by first_offset"
)
CLEAN = [(0, 1, 2, 2, 0, 6, 4, 1, 1)]


def psql(sql, db="ltw"):
    cmd = ["docker", "exec", "ltw-postgres", "psql", "-X", "-q", "-v", "ON_ERROR_STOP=1"]
    subprocess.run([*cmd, "-U", ADMIN_USER, "-d", db, "-c", sql], check=True, capture_output=True)


@pytest.fixture
def conn():
    name = f"ltw_it_{uuid.uuid4().hex[:8]}"
    psql(f"create database {name}")
    try:
        env = {**os.environ, "MIGRATE_DB": name}
        subprocess.run(["bash", "docker/migrate.sh"], cwd=ROOT, env=env, check=True)
        dsn = app_dsn(name)
        with psycopg.connect(dsn, autocommit=True) as c:
            yield c
    finally:
        psql(f"drop database {name} with (force)")


class FakeStream:
    def __init__(self, bodies):
        self.bodies, self.acked = bodies, []

    def consume(self, stream, offset, prefetch, idle_s):
        o = offset
        for _ in range(1000):
            if o < len(self.bodies) and o - max(self.acked, default=offset) < prefetch:
                yield Delivery(o, self.bodies[o], {}, o + 1)
                o += 1
            else:
                yield None
        raise RuntimeError("stalled: prefetch window full and nothing acked")

    def ack(self, tag):
        self.acked.append(tag)


def ctx(root):
    return lander.LanderContext(landing.Roots(root / "lake", root / "payloads"), PATS, 3600)


def run(root, conn, bodies=(MSG_A, MSG_B), stop_after=1):
    return lander.run_lander(ctx(root), FakeStream(list(bodies)), conn, stop_after=stop_after)


def snapshot(root):
    return {
        p.relative_to(root).as_posix(): pq.read_table(p).to_pylist()
        for p in sorted(root.rglob("*.parquet"))
    }


def manifest(conn):
    return conn.execute(
        "select kind, source, first_offset, last_offset, rows from ops.landing_file order by path"
    ).fetchall()


def test_clean_run_commits_counts_files_and_acks(conn, tmp_path):
    stream = FakeStream([MSG_A, MSG_B])
    assert lander.run_lander(ctx(tmp_path), stream, conn, stop_after=1) == 0
    assert conn.execute(LEDGER).fetchall() == CLEAN
    assert manifest(conn) == [
        ("payloads", "assistant", 0, 1, 3),
        ("spans", "assistant", 0, 1, 2),
        ("spans", "traffic", 0, 1, 2),
    ]
    assert stream.acked == [2]


def test_crash_after_file_write_before_commit_reruns_to_the_same_files(conn, tmp_path, monkeypatch):
    def killed(conn, flush):
        raise RuntimeError("killed before commit")

    with monkeypatch.context() as m:
        m.setattr(lander, "commit", killed)
        with pytest.raises(RuntimeError):
            run(tmp_path, conn)
    before = snapshot(tmp_path)
    assert len(before) == 3
    assert conn.execute(LEDGER).fetchall() == []
    assert run(tmp_path, conn) == 0
    assert snapshot(tmp_path) == before
    assert conn.execute(LEDGER).fetchall() == CLEAN
    assert len(manifest(conn)) == 3


def test_crash_mid_write_leaves_a_tmp_then_reruns_clean(conn, tmp_path, monkeypatch):
    real, calls = landing.pq.write_table, []

    def dies_on_second(table, where, **kw):
        calls.append(where)
        if len(calls) == 2:
            Path(where).write_bytes(b"PAR1 half a file")
            raise RuntimeError("killed mid write")
        real(table, where, **kw)

    with monkeypatch.context() as m:
        m.setattr(landing.pq, "write_table", dies_on_second)
        with pytest.raises(RuntimeError):
            run(tmp_path, conn)
    stale = list(tmp_path.rglob("*.tmp"))
    assert len(stale) == 1
    assert run(tmp_path, conn) == 0
    assert list(tmp_path.rglob("*.tmp")) == stale
    assert len(snapshot(tmp_path)) == 3
    assert conn.execute(LEDGER).fetchall() == CLEAN


def test_crash_after_commit_before_ack_does_not_land_twice(conn, tmp_path):
    class AckDies(FakeStream):
        def ack(self, tag):
            raise RuntimeError("killed before ack")

    with pytest.raises(RuntimeError):
        lander.run_lander(ctx(tmp_path), AckDies([MSG_A, MSG_B]), conn, stop_after=1)
    before = snapshot(tmp_path)
    assert run(tmp_path, conn, (MSG_A, MSG_B, MSG_B), stop_after=2) == 0
    assert conn.execute(LEDGER).fetchall() == [*CLEAN, (2, 2, 1, 1, 0, 3, 3, 0, 0)]
    after = snapshot(tmp_path)
    assert {k: after[k] for k in before} == before
    assert len(after) == 6


def test_a_stale_instance_is_fenced_and_writes_no_ledger_row(conn, tmp_path, monkeypatch):
    assert run(tmp_path, conn) == 0
    monkeypatch.setattr(lander.ledger, "next_offset", lambda conn, consumer, stream: 1)
    assert run(tmp_path / "zombie", conn) == lander.FENCED
    assert conn.execute(LEDGER).fetchall() == CLEAN
    assert len(manifest(conn)) == 3


SKIPPED_AT_1 = [
    (0, 0, 1, 1, 0, 3, 2, 0, 1),
    (1, 1, 1, 0, 1, 0, 0, 0, 0),
    (2, 2, 1, 1, 0, 3, 3, 0, 0),
]


def test_undecodable_message_commits_the_buffer_then_is_dead_lettered_with_a_page(
    conn, tmp_path, capsys
):
    bodies = (MSG_A, GARBAGE, MSG_B)
    assert run(tmp_path, conn, bodies, stop_after=2) == 0
    assert conn.execute(LEDGER).fetchall() == SKIPPED_AT_1
    assert conn.execute(ALERTS).fetchall() == [("undecodable", "page", "otlp_spans")]
    assert lander.skip_offset(conn, 1) == lander.UNDECODABLE
    assert "lander: page" not in capsys.readouterr().err


def test_a_crash_after_the_skip_commit_resumes_after_the_skipped_offset(conn, tmp_path):
    class AckOfSkipDies(FakeStream):
        def ack(self, tag):
            if tag == 2:
                raise RuntimeError("killed before the skip ack")
            super().ack(tag)

    bodies = [MSG_A, GARBAGE, MSG_B]
    with pytest.raises(RuntimeError, match="skip ack"):
        lander.run_lander(ctx(tmp_path), AckOfSkipDies(bodies), conn, stop_after=2)
    assert run(tmp_path, conn, bodies, stop_after=2) == 0
    assert conn.execute(LEDGER).fetchall() == SKIPPED_AT_1
    assert conn.execute(ALERTS).fetchall() == [("undecodable", "page", "otlp_spans")]
    assert sorted(r[:4] for r in manifest(conn)) == [
        ("payloads", "assistant", 2, 2),
        ("spans", "assistant", 2, 2),
        ("spans", "traffic", 0, 0),
        ("spans", "traffic", 2, 2),
    ]


def test_lands_messages_published_to_its_own_stream_on_the_running_broker(
    conn, tmp_path, monkeypatch
):
    name = stream_name("test")
    monkeypatch.setattr(lander, "STREAM", name)
    stream = Stream(AMQP)
    try:
        with scratch_stream(name):
            stream.publish_batch(name, [(MSG_A, {}), (MSG_B, {})])
            assert lander.run_lander(ctx(tmp_path), stream, conn, stop_after=1) == 0
    finally:
        stream.close()
    assert conn.execute(LEDGER).fetchall() == CLEAN
    spans = [r for k, v in snapshot(tmp_path).items() if k.startswith("lake/") for r in v]
    ids = {r["span_id"] for r in spans}
    assert {ROOT_A, CHAT_A, CHAT_B, EOR_B} <= ids
    payloads = str(snapshot(tmp_path / "payloads"))
    assert "mail **** please" in payloads and "bob@example.com" not in payloads


def test_a_full_prefetch_window_flushes_instead_of_stalling(conn, tmp_path, monkeypatch):
    monkeypatch.setattr(lander, "PREFETCH", 2)
    assert run(tmp_path, conn, (MSG_A, MSG_B, MSG_B), stop_after=2) == 0
    assert [r[:2] for r in conn.execute(LEDGER).fetchall()] == [(0, 1), (2, 2)]


def test_a_parent_span_id_of_the_wrong_length_is_counted_invalid_and_its_sibling_lands(
    conn, tmp_path
):
    bad = span(TRACE_A, CHAT_A, "chat", H05, H05, parent=b"\x01" * 4)
    msg = request(("traffic", [bad, span(TRACE_A, ROOT_A, "chat_turn", H05, H05)]))
    assert run(tmp_path, conn, (msg,), stop_after=0) == 0
    assert conn.execute(LEDGER).fetchall() == [(0, 0, 1, 1, 0, 2, 1, 0, 1)]
    assert conn.execute(ALERTS).fetchall() == []
    assert manifest(conn) == [("spans", "traffic", 0, 0, 1)]


def test_expiry_deletes_old_payload_files_and_rows_only(conn, tmp_path):
    assert run(tmp_path, conn) == 0
    before = snapshot(tmp_path)
    psql("update ops.landing_file set landed_at = now() - interval '22 days'", conn.info.dbname)
    roots = ctx(tmp_path).roots
    assert lander.expire_payloads(conn, roots, timedelta(days=23)) == 0
    assert lander.expire_payloads(conn, roots, timedelta(days=21)) == 1
    assert lander.expire_payloads(conn, roots, timedelta(days=21)) == 0
    assert manifest(conn) == [("spans", "assistant", 0, 1, 2), ("spans", "traffic", 0, 1, 2)]
    gone = {k for k in before if k.startswith("payloads/")}
    assert len(gone) == 1
    assert snapshot(tmp_path) == {k: v for k, v in before.items() if k not in gone}


def test_a_second_lander_is_refused_the_ledger_lock(conn):
    dsn = app_dsn(conn.info.dbname)
    first = ledger.lock(dsn, lander.CONSUMER, lander.STREAM)
    assert first is not None
    try:
        assert ledger.lock(dsn, lander.CONSUMER, lander.STREAM) is None
        assert ledger.lock(dsn, lander.CONSUMER, lander.STREAM, first) is first
    finally:
        first.close()
    second = ledger.lock(dsn, lander.CONSUMER, lander.STREAM)
    assert second is not None
    second.close()


class CommitFails:
    def __init__(self, conn):
        self.conn = conn

    def execute(self, *a):
        return self.conn.execute(*a)

    @contextlib.contextmanager
    def transaction(self):
        with self.conn.transaction():
            yield
            raise psycopg.OperationalError("commit failed")


def test_a_failed_commit_leaves_the_payload_files_and_rows_in_place(conn, tmp_path):
    assert run(tmp_path, conn) == 0
    before = snapshot(tmp_path)
    psql("update ops.landing_file set landed_at = now() - interval '22 days'", conn.info.dbname)
    with pytest.raises(psycopg.OperationalError):
        lander.expire_payloads(CommitFails(conn), ctx(tmp_path).roots, timedelta(days=21))
    assert snapshot(tmp_path) == before
    assert [r[0] for r in manifest(conn)].count("payloads") == 1


def test_a_bug_in_decode_stops_the_lander_and_dead_letters_nothing(conn, tmp_path, monkeypatch):
    def broken(body, offset, pats):
        raise RuntimeError("bug in decode")

    monkeypatch.setattr(lander.otlp, "decode", broken)
    with pytest.raises(RuntimeError, match="bug in decode"):
        run(tmp_path, conn, (MSG_A, MSG_B), stop_after=1)
    assert conn.execute(LEDGER).fetchall() == []
    assert conn.execute(ALERTS).fetchall() == []


def test_a_value_error_out_of_decode_stops_the_lander_and_dead_letters_nothing(
    conn, tmp_path, monkeypatch
):
    def broken(body, offset, pats):
        raise ValueError("bug in decode")

    monkeypatch.setattr(lander.otlp, "decode", broken)
    with pytest.raises(ValueError, match="bug in decode"):
        run(tmp_path, conn, (MSG_A, MSG_B), stop_after=1)
    assert conn.execute(LEDGER).fetchall() == []
    assert conn.execute(ALERTS).fetchall() == []


def test_content_nested_500_deep_lands_as_raw_string_and_is_counted(conn, tmp_path):
    deep = {"gen_ai.tool.call.arguments": "[" * 500 + "]" * 500}
    msg = request(("assistant", [span(TRACE_A, ROOT_A, "execute_tool x", H05, H05, deep)]))
    assert run(tmp_path, conn, (msg,), stop_after=0) == 0
    assert conn.execute(LEDGER).fetchall() == [(0, 0, 1, 1, 0, 1, 1, 0, 0)]
    assert conn.execute(ALERTS).fetchall() == []
    metric = "select value from ops.metric where name = 'content_not_json'"
    assert conn.execute(metric).fetchall() == [(1,)]
