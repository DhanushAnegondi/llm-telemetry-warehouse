import argparse
import importlib
import sys

from scripts.drills.common import report

NAMES = (
    "dup_export", "late_child", "price", "judge_swap", "pii", "propagation", "lander_crash",
    "modeler_crash", "pg_down", "rmq_restart",
)  # fmt: skip


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m scripts.drills")
    p.add_argument("name", choices=NAMES)
    p.add_argument("--day", help="YYYY-MM-DD, the replay day of a dev-stack drill")
    p.add_argument("--after", type=int, default=20, help="seconds of replay before the fault")
    p.add_argument("--hold", type=int, help="seconds the fault lasts")
    p.add_argument("--settle", type=int, default=600, help="seconds to wait for the pipeline")
    p.add_argument("--reprice", action="store_true", help="price: only undo the drill")
    p.add_argument("--trace", help="late_child: hex trace id of the live agent trace")
    p.add_argument("--log", default="data/assistant/usage.jsonl", help="late_child usage log")
    p.add_argument("--late-before", type=int, help="late_child: late_spans total before the run")
    p.add_argument("--clean-cost", help="lander_crash: cost of a clean run of the same day")
    a = p.parse_args(argv)
    mod = importlib.import_module(f"scripts.drills.{a.name}")
    for flag in getattr(mod, "NEEDS", ()):
        if getattr(a, flag) is None:
            p.error(f"{a.name} needs --{flag.replace('_', '-')}")
    print(f"drill {a.name}: {mod.NAME}")
    return report(a.name, mod.run(a))


if __name__ == "__main__":
    sys.exit(main())
