from decimal import Decimal

from scripts.drills.common import (
    backlog,
    dev_conn,
    docker,
    during_replay,
    eq,
    traffic_traces,
    wait_until,
)

NAME = "Lander crash mid-file"
NEEDS_DAY = True


def checks(sent, traces, cost, clean_cost):
    return [
        eq("trace_count_equals_turns_sent", sent, traces),
        eq("cost_usd_equals_clean_run", clean_cost, cost),
    ]


def run(args):
    sent, _ = during_replay(
        args.day,
        args.after,
        lambda: docker("kill", "-s", "KILL", "ltw-lander"),
        lambda: docker("start", "ltw-lander"),
        args.hold if args.hold is not None else 30,
    )
    with dev_conn() as conn:
        traces = wait_until(lambda: traffic_traces(conn), sent, args.settle)
        (cost,) = conn.execute(
            "select coalesce(sum(cost_usd), 0) from mart.trace where source = 'traffic'"
        ).fetchone()
        print(f"stream_backlog {backlog(conn)}")
    return checks(sent, traces, cost, Decimal(args.clean_cost))
