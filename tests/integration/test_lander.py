import os
import subprocess
import uuid
from pathlib import Path

import psycopg
import pyarrow.parquet as pq
import pytest
from tests.unit.telemetry.spans import GARBAGE, MSG_A, MSG_B

from telemetry import lander, landing, ledger, pii
from telemetry.rmq import Delivery, Stream

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]
ADMIN = os.environ.get("POSTGRES_USER") or "ltw_admin"
APP_PW = os.environ.get("LTW_APP_PASSWORD") or "ltw_dev_app"
AMQP = os.environ.get("LTW_AMQP_URL") or "amqp://{}:{}@127.0.0.1:55672/%2F".format(
    os.environ.get("RABBITMQ_DEFAULT_USER") or "ltw",
    os.environ.get("RABBITMQ_DEFAULT_PASS") or "ltw_dev_rabbit",
)
PATS = pii.patterns(ROOT / "collector/config.yaml")
LEDGER = (
    "select first_offset, last_offset, n_in, n_out, n_dlq, spans_decoded, spans_landed,"
    " spans_dup, spans_invalid from ops.stream_commit where consumer_id = 'lander'"
    " order by first_offset"
)
CLEAN = [(0, 1, 2, 2, 0, 6, 4, 1, 1)]


def psql(sql):
    cmd = ["docker", "exec", "ltw-postgres", "psql", "-X", "-q", "-v", "ON_ERROR_STOP=1"]
    subprocess.run([*cmd, "-U", ADMIN, "-d", "ltw", "-c", sql], check=True, capture_output=True)


@pytest.fixture
def conn():
    name = f"ltw_it_{uuid.uuid4().hex[:8]}"
    psql(f"create database {name}")
    try:
        env = {**os.environ, "MIGRATE_DB": name}
        subprocess.run(["bash", "docker/migrate.sh"], cwd=ROOT, env=env, check=True)
        dsn = f"postgresql://ltw_app:{APP_PW}@127.0.0.1:55432/{name}"
        with psycopg.connect(dsn, autocommit=True) as c:
            yield c
    finally:
        psql(f"drop database {name} with (force)")


class FakeStream:
    def __init__(self, bodies):
        self.bodies, self.acked = bodies, []

    def consume(self, stream, offset, prefetch, idle_s):
        for o in range(offset, len(self.bodies)):
            yield Delivery(o, self.bodies[o], {}, o + 1)
        while True:
            yield None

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
    assert len(list(tmp_path.rglob("*.tmp"))) == 1
    assert run(tmp_path, conn) == 0
    assert list(tmp_path.rglob("*.tmp")) == []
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


def test_undecodable_message_commits_the_buffer_first_then_skip_offset(conn, tmp_path):
    bodies = (MSG_A, GARBAGE, MSG_B)
    assert run(tmp_path, conn, bodies, stop_after=2) == lander.UNDECODABLE
    assert conn.execute(LEDGER).fetchall() == [(0, 0, 1, 1, 0, 3, 2, 0, 1)]
    assert lander.skip_offset(conn, 2) == lander.UNDECODABLE
    assert lander.skip_offset(conn, 1) == 0
    assert run(tmp_path, conn, bodies, stop_after=2) == 0
    assert conn.execute(LEDGER).fetchall() == [
        (0, 0, 1, 1, 0, 3, 2, 0, 1),
        (1, 1, 1, 0, 1, 0, 0, 0, 0),
        (2, 2, 1, 1, 0, 3, 3, 0, 0),
    ]


def test_lands_messages_published_to_otlp_spans_on_the_running_broker(conn, tmp_path):
    stream = Stream(AMQP)
    try:
        tail = stream.tail_offset(lander.STREAM)
        if tail > 0:
            seed = ledger.CommitCounts(0, 0, 0, 0, 0, 0, 0)
            with conn.transaction():
                ledger.insert_commit(conn, "lander", lander.STREAM, tail - 1, tail - 1, counts=seed)
        stream.publish_batch(lander.STREAM, [(MSG_A, {}), (MSG_B, {})])
        last = stream.tail_offset(lander.STREAM) - 1
        assert lander.run_lander(ctx(tmp_path), stream, conn, stop_after=last) == 0
    finally:
        stream.close()
    got = conn.execute(LEDGER + " offset %s", (1 if tail > 0 else 0,)).fetchall()
    assert [r[2:] for r in got] == [(2, 2, 0, 6, 4, 1, 1)]
    assert (got[0][0], got[0][1]) == (tail, last)
    assert len(snapshot(tmp_path)) == 3
