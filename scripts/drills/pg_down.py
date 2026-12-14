from scripts.drills.common import (
    backlog,
    dev_conn,
    docker,
    during_replay,
    replay_checks,
    traffic_traces,
    wait_until,
)

NAME = "Postgres down"
NEEDS_DAY = True


def run(args):
    sent, dropped = during_replay(
        args.day,
        args.after,
        lambda: docker("stop", "ltw-postgres"),
        lambda: docker("start", "ltw-postgres"),
        args.hold if args.hold is not None else 120,
    )
    with dev_conn() as conn:
        traces = wait_until(lambda: traffic_traces(conn), sent, args.settle)
        return replay_checks(
            sent, dropped, traces, wait_until(lambda: backlog(conn), 0, args.settle)
        )
