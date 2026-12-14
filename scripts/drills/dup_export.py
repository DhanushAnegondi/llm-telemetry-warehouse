from decimal import Decimal

from scripts.drills.common import eq
from scripts.drills.pipeline import replay_bodies, scratch

NAME = "Duplicate export"
TURNS = 50
WANT_COST = Decimal("0.125")
TOTALS = "select count(*), coalesce(sum(cost_usd), 0), coalesce(max(revision), 0) from mart.trace"


def checks(before, after):
    return [
        eq("trace_rows_unchanged", before[0], after[0]),
        eq("cost_usd_unchanged", before[1], after[1]),
        eq("max_revision_unchanged", before[2], after[2]),
    ]


def run(args):
    with scratch("dup") as s:
        bodies = replay_bodies(TURNS, "r-drill-dup")
        s.publish(bodies)
        s.land()
        s.model()
        before = s.rows(TOTALS)[0]
        tail = s.publish(bodies[:TURNS])
        s.land()
        s.model()
        after = s.rows(TOTALS)[0]
    print("SKIP dup_export gold_has_0_duplicates: needs spark daily, runs in M3.1")
    return [
        eq("stream_messages_after_republish", TURNS + 1 + TURNS, tail),
        eq("hand_traces", TURNS, before[0]),
        eq("hand_cost_usd", WANT_COST, before[1]),
        *checks(before, after),
    ]
