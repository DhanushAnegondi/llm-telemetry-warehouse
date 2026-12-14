import signal
import sys

from telemetry import daily, lander, modeler, monitor

COMMANDS = {
    "lander": lander.main,
    "modeler": modeler.main,
    "monitor": monitor.main,
    "daily-inputs": daily.inputs_main,
    "load-daily": daily.load_main,
}
BATCH = {"daily-inputs", "load-daily"}


def main(argv: list[str]) -> int:
    if not argv or argv[0] not in COMMANDS:
        print(f"usage: python -m telemetry {{{'|'.join(COMMANDS)}}} [args]", file=sys.stderr)
        return 2
    if argv[0] in BATCH:
        return COMMANDS[argv[0]](argv[1:])
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        return COMMANDS[argv[0]](argv[1:])
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
