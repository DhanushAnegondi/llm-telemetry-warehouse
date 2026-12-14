import contextlib
import os
import tempfile
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from uuid import uuid4

import psycopg
from opentelemetry.exporter.otlp.proto.common.trace_encoder import encode_spans
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult
from psycopg import sql
from psycopg.conninfo import make_conninfo
from scripts.drills.scratch_stream import AMQP, scratch_stream, stream_name

import genai
from telemetry import lander, landing, modeler, pii
from telemetry.rmq import Stream
from traffic.replay import ID_SOURCE, replay
from traffic.usage import Usage
from traffic.wildchat import Message, Turn

ROOT = Path(__file__).resolve().parents[2]
ADMIN_DSN = os.environ.get(
    "LTW_TEST_ADMIN_DSN", "postgresql://ltw_admin:ltw_dev_admin@127.0.0.1:55432/ltw"
)
APP_PW = os.environ.get("LTW_APP_PASSWORD") or "ltw_dev_app"
GPT4 = "gpt-4-1106-preview"
HAIKU = "claude-haiku-5-5"
PRICES = (
    "insert into ref.price (provider, model, min_prompt_tokens, valid_from, input_per_mtok,"
    " output_per_mtok, cache_read_per_mtok, cache_write_per_mtok, drill, source_card, source_url,"
    " observed_on) values ('openai', %s, 0, '2023-11-06Z', 10, 30, null, null, false, 'oa-5', 'u',"
    " %s), ('anthropic', %s, 0, '2026-12-14Z', 0.1, 0.5, 0.01, 0.125, false, 'cl-4', 'u', %s)"
)
TURN_IN, TURN_OUT = 100, 50


class Capture(SpanExporter):
    def __init__(self) -> None:
        self.bodies: list[bytes] = []

    def export(self, spans):
        by_trace: dict[int, list] = {}
        for s in spans:
            by_trace.setdefault(s.context.trace_id, []).append(s)
        self.bodies += [encode_spans(g).SerializeToString() for g in by_trace.values()]
        return SpanExportResult.SUCCESS

    def shutdown(self) -> None:
        pass


def turns(n: int, text=lambda i: f"synthetic question number {i}"):
    return [
        Turn(
            i,
            f"conv-{i}",
            GPT4,
            datetime(2024, 2, 17, 10, i // 60, i % 60, tzinfo=UTC),
            0,
            (Message("user", text(i)),),
            f"synthetic answer {i}",
            "English",
            "Nowhere",
            False,
            False,
        )
        for i in range(n)
    ]


def replay_bodies(n: int, run: str, text=lambda i: f"synthetic question number {i}") -> list[bytes]:
    cap = Capture()
    producer = genai.setup("traffic", cap, id_source=ID_SOURCE, replay_run=run)
    stats = replay(turns(n, text), 1e9, producer, lambda _h, _r: Usage(TURN_IN, TURN_OUT))
    genai.shutdown(producer)
    assert stats.spans_dropped == 0, stats
    return cap.bodies


@dataclass
class Scratch:
    app: str
    owner: psycopg.Connection
    conn: psycopg.Connection
    lake: Path
    payloads: Path
    stream_name: str
    stream: Stream

    def publish(self, bodies: list[bytes]) -> int:
        self.stream.publish_batch(self.stream_name, [(b, {}) for b in bodies])
        return self.stream.tail_offset(self.stream_name)

    def land(self) -> None:
        ctx = lander.LanderContext(
            landing.Roots(self.lake, self.payloads), pii.patterns(ROOT / "collector/config.yaml")
        )
        tail = self.stream.tail_offset(self.stream_name)
        assert lander.run_lander(ctx, self.stream, self.conn, stop_after=tail - 1) == 0

    def model(self) -> modeler.PassStats:
        return modeler.run_pass(self.conn, self.lake)

    def rows(self, query: str, params=()) -> list[tuple]:
        return self.conn.execute(query, params or None).fetchall()


@contextlib.contextmanager
def scratch(tag: str, stream: str | None = None):
    db = f"ltw_drill_{uuid4().hex[:10]}"
    stream = stream or stream_name(tag)
    with (
        psycopg.connect(ADMIN_DSN, autocommit=True, connect_timeout=5) as admin,
        scratch_stream(stream),
        tempfile.TemporaryDirectory() as tmp,
    ):
        admin.execute(sql.SQL("create database {}").format(sql.Identifier(db)))
        old, lander.STREAM = lander.STREAM, stream
        try:
            owner = psycopg.connect(make_conninfo(ADMIN_DSN, dbname=db), autocommit=True)
            app = make_conninfo(ADMIN_DSN, dbname=db, user="ltw_app", password=APP_PW)
            stream_conn = Stream(AMQP)
            try:
                for m in sorted((ROOT / "sql/migrations").glob("*.sql")):
                    owner.execute(m.read_text())
                owner.execute(PRICES, (GPT4, date(2026, 12, 14), HAIKU, date(2026, 12, 14)))
                lake, payloads = Path(tmp) / "lake", Path(tmp) / "payloads"
                with psycopg.connect(app, autocommit=True) as conn:
                    yield Scratch(app, owner, conn, lake, payloads, stream, stream_conn)
            finally:
                stream_conn.close()
                owner.close()
        finally:
            lander.STREAM = old
            admin.execute(sql.SQL("drop database {} with (force)").format(sql.Identifier(db)))
