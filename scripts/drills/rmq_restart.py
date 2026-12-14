from scripts.drills.common import docker, replay_drill, replay_drill_checks

NAME = "RabbitMQ restart"
NEEDS = ("day",)
checks = replay_drill_checks


def run(args):
    rep, base, traces, lag, _ = replay_drill(
        args, lambda: docker("restart", "ltw-rabbitmq"), lambda: None, 1
    )
    return checks(rep, base, traces, lag)
