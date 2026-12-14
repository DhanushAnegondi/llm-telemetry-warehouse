import json
from decimal import Decimal
from pathlib import Path

from scripts.drills.common import dev_conn, eq

from assistant.agent import cost_usd

NAME = "Late child span"
NEEDS = ("trace", "late_before")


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


def run(args):
    log = Path(args.log)
    with dev_conn() as conn:
        rev, calls, cost = conn.execute(
            "select revision, n_calls, cost_usd from mart.trace where trace_id = %s",
            (bytes.fromhex(args.trace),),
        ).fetchone()
        (late,) = conn.execute(
            "select coalesce(sum(value), 0) from ops.metric where name = 'late_spans'"
        ).fetchone()
    return checks(rev, calls, cost, priced_from_log(log, args.trace), int(late) - args.late_before)
