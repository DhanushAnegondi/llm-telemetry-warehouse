import tempfile
import time
from decimal import Decimal
from pathlib import Path

from anthropic.types import CacheCreation, Message, TextBlock, ToolUseBlock, Usage
from scripts.drills.common import ROOT, eq, over
from scripts.drills.pipeline import Capture, scratch

import genai
from assistant import agent
from telemetry import monitor

NAME = "Broken context propagation"
WANT_COST = Decimal("0.0003")


def _usage():
    return Usage(
        input_tokens=1000,
        output_tokens=100,
        cache_read_input_tokens=0,
        cache_creation_input_tokens=0,
        cache_creation=CacheCreation(ephemeral_5m_input_tokens=0, ephemeral_1h_input_tokens=0),
    )


def _msg(n, content, stop):
    return Message(
        id=f"msg_{n}", type="message", role="assistant", model=agent.MODEL, content=content,
        stop_reason=stop, usage=_usage(),
    )  # fmt: skip


class FakeClient:
    def __init__(self):
        args = {"days_since_delivery": 10, "item_state": "unopened"}
        tool = ToolUseBlock(type="tool_use", id="toolu_1", name="check_refund", input=args)
        self.msgs = [
            _msg(1, [tool], "tool_use"),
            _msg(2, [TextBlock(type="text", text="ok")], "end_turn"),
        ]
        self.messages = self

    def create(self, **kw):
        return self.msgs.pop(0)


def checks(orphans, spans, zero_call_traces, pages, hourly_cost):
    return [
        eq("orphan_spans", 1, orphans),
        over("orphan_span_rate_pct", 1.0, 100 * orphans / spans),
        eq("zero_call_traces", 1, zero_call_traces),
        eq("page_alerts_orphan_span_rate", 1, pages),
        eq("cost_hourly_usd_is_the_two_calls_only", WANT_COST, hourly_cost),
    ]


def run(args):
    cap = Capture()
    producer = genai.setup("assistant", cap)
    with tempfile.TemporaryDirectory() as tmp:
        agent.answer(
            "may I return an unopened item", "assistant-v1", FakeClient(), Path(tmp) / "u.jsonl",
            producer=producer, propagate=False,
        )  # fmt: skip
    genai.end_of_run(producer, time.time_ns(), 1)
    genai.shutdown(producer)
    with scratch("prop") as s:
        s.publish(cap.bodies)
        s.land()
        s.model()
        rows = s.rows((ROOT / "sql/monitor/orphan_rate.sql").read_text())
        monitor.apply(s.conn, list(monitor._orphans(rows)), None)
        pages = s.rows(
            "select count(*) from ops.alert"
            " where check_id = 'orphan_span_rate' and severity = 'page'"
        )[0][0]
        zero = s.rows("select count(*) from mart.trace where n_calls = 0")[0][0]
        cost = s.rows("select coalesce(sum(cost_usd), 0) from mart.cost_hourly")[0][0]
    print(f"orphan_rate rows (source, orphans, spans): {rows}")
    (_, orphans, spans) = rows[0]
    return checks(orphans, spans, zero, pages, cost)
