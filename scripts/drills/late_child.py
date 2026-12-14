import json
import time
from decimal import Decimal
from pathlib import Path

from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from scripts.drills.common import dev_conn, eq
from scripts.drills.propagation import FakeClient

import genai
from assistant import agent
from assistant.agent import cost_usd

NAME = "Late child span"
POLL_S = 5


def checks(revision, n_calls, cost, want_cost, late_spans):
    return [
        eq("revision", 2, revision),
        eq("n_calls", 2, n_calls),
        eq("cost_usd_both_calls", want_cost, cost),
        eq("late_spans", 1, late_spans),
    ]


def priced_from_log(log: Path, trace_hex: str) -> Decimal:
    lines = (json.loads(x) for x in log.read_text().splitlines())
    return sum((cost_usd(x["usage"]) for x in lines if x["trace_id"] == trace_hex), Decimal(0))


def produce(log: Path, producer) -> str:
    agent.answer(
        "may I return an unopened item", "assistant-v1", FakeClient(), log, producer=producer
    )
    return json.loads(log.read_text().splitlines()[-1])["trace_id"]


def run(args):
    log = Path(args.log)
    producer = genai.setup("assistant", OTLPSpanExporter())
    try:
        trace = produce(log, producer)
    finally:
        genai.end_of_run(producer, time.time_ns(), 1)
    print(f"trace {trace}: two model calls from the producer path, wait for the modeler")
    return verify(log, trace, args.settle)


def verify(log: Path, trace: str, settle_s: int):
    with dev_conn() as conn:
        deadline = time.monotonic() + settle_s
        while not (
            row := conn.execute(
                "select revision, n_calls, cost_usd from mart.trace where trace_id = %s",
                (bytes.fromhex(trace),),
            ).fetchone()
        ):
            if time.monotonic() > deadline:
                return [eq("trace_in_mart", trace, None)]
            time.sleep(POLL_S)
        rev, calls, cost = row
        (late,) = conn.execute(
            "select coalesce(sum(value), 0) from ops.metric where name = 'late_spans'"
        ).fetchone()
    return checks(rev, calls, cost, priced_from_log(log, trace), int(late))
