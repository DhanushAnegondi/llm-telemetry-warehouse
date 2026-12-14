"""Local CI: format, lint, unit, then integration when the dev stack is up.

Writes ci-result.json (sha, steps, exit codes, durations, counts). Exit 1 if any step failed.
"""

import json
import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

STACK = [("postgres", 55432), ("rabbitmq", 55672)]
# test_daily starts the Spark container (about 1 GB, JVM): not part of the push gate.
STEPS = [
    ("format", ["uv", "run", "ruff", "format", "--check", "."]),
    ("lint", ["uv", "run", "ruff", "check", "."]),
    ("unit", ["uv", "run", "pytest", "tests/unit", "-q"]),
    (
        "integration",
        [
            "uv",
            "run",
            "pytest",
            "tests/integration",
            "-q",
            "--ignore=tests/integration/test_daily.py",
        ],
    ),
]


def counts(output):
    found = {k: int(n) for n, k in re.findall(r"(\d+) (passed|failed|skipped|error)", output)}
    return {k: found.get(k, 0) for k in ("passed", "failed", "skipped")}


def down_ports():
    out = []
    for name, port in STACK:
        with socket.socket() as s:
            s.settimeout(1)
            if s.connect_ex(("127.0.0.1", port)) != 0:
                out.append(f"{name} 127.0.0.1:{port}")
    return out


def run(name, cmd):
    start = time.monotonic()
    p = subprocess.run(cmd, capture_output=True, text=True)
    print(p.stdout + p.stderr, end="")
    step = {"name": name, "exit": p.returncode, "seconds": round(time.monotonic() - start, 1)}
    if name in ("unit", "integration"):
        step |= counts(p.stdout)
        if p.returncode == 0 and step["passed"] == 0:
            step |= {"exit": 1, "reason": "0 tests passed"}
    return step


def git(*args):
    return subprocess.run(["git", *args], capture_output=True, text=True).stdout.strip()


def main():
    steps = []
    for name, cmd in STEPS:
        if name == "integration" and (down := down_ports()):
            reason = "dev stack not up: " + ", ".join(down) + " unreachable"
            print(f"CI SKIP integration: {reason}")
            steps.append({"name": name, "status": "skipped", "reason": reason, "exit": None})
            continue
        print(f"== {name}: {' '.join(cmd)}")
        steps.append(run(name, cmd))
        if steps[-1]["exit"] != 0:
            break
    failed = any(s["exit"] for s in steps)
    skipped = any(s.get("status") == "skipped" for s in steps)
    state = "failure" if failed else "partial" if skipped else "success"
    allow = os.environ.get("CI_ALLOW_PARTIAL") == "1"
    result = {
        "sha": git("rev-parse", "HEAD"),
        "dirty": bool(git("status", "--porcelain", "--untracked-files=no")),
        "state": state,
        "steps": steps,
    }
    Path("ci-result.json").write_text(json.dumps(result, indent=2) + "\n")
    print(f"CI {result['state'].upper()} (ci-result.json)")
    if state == "partial":
        print(
            "CI PARTIAL: integration did not run; "
            + ("allowed by CI_ALLOW_PARTIAL=1" if allow else "set CI_ALLOW_PARTIAL=1 to accept")
        )
    sys.exit(0 if state == "success" or (state == "partial" and allow) else 1)


if __name__ == "__main__":
    main()
