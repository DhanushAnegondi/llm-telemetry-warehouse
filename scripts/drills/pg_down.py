from scripts.drills.common import docker, replay_drill, replay_drill_checks

NAME = "Postgres down"
NEEDS = ("day",)
checks = replay_drill_checks


def run(args):
    rep, base, traces, lag, _ = replay_drill(
        args, lambda: docker("stop", "ltw-postgres"), lambda: docker("start", "ltw-postgres"), 120
    )
    return checks(rep, base, traces, lag)
