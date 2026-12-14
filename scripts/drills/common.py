import os
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SENT = re.compile(r"turns_sent=(\d+) spans_dropped=(\d+) export_failures=(\d+)")


@dataclass(frozen=True)
class Check:
    name: str
    want: object
    got: object
    ok: bool


def eq(name, want, got) -> Check:
    return Check(name, want, got, want == got)


def over(name, floor, got) -> Check:
    return Check(name, f"> {floor}", got, got > floor)


def report(drill: str, checks: list[Check]) -> int:
    for c in checks:
        print(f"{'PASS' if c.ok else 'FAIL'} {drill} {c.name}: want {c.want} got {c.got}")
    bad = [c for c in checks if not c.ok]
    ok = bool(checks) and not bad
    print(f"{'PASS' if ok else 'FAIL'} {drill}: {len(checks) - len(bad)}/{len(checks)} checks")
    return 0 if ok else 1


def replay_checks(sent: int, dropped: int, traces: int, backlog: int) -> list[Check]:
    return [
        eq("trace_count_equals_turns_sent", sent, traces),
        eq("spans_dropped", 0, dropped),
        eq("stream_backlog", 0, backlog),
    ]


def dev_conn():
    import psycopg

    return psycopg.connect(os.environ["PG_DSN"], autocommit=True, connect_timeout=5)


def docker(*args: str) -> None:
    subprocess.run(["docker", *args], check=True, capture_output=True, text=True)


def start_replay(day: str) -> subprocess.Popen:
    return subprocess.Popen(
        ["make", "replay", f"DAY={day}"],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )


def during_replay(day: str, after_s: int, inject, restore, hold_s: int) -> tuple[int, int]:
    proc = start_replay(day)
    try:
        proc.wait(timeout=after_s)
    except subprocess.TimeoutExpired:
        inject()
        try:
            proc.wait(timeout=hold_s)
        except subprocess.TimeoutExpired:
            pass
        restore()
    out = proc.communicate(timeout=3600)[0]
    m = SENT.search(out)
    if not m:
        raise RuntimeError(f"replay printed no turns_sent line: {out[-400:]}")
    return int(m[1]), int(m[2])


def wait_until(probe, want, timeout_s: int):
    deadline, got = time.monotonic() + timeout_s, probe()
    while got != want and time.monotonic() < deadline:
        time.sleep(5)
        got = probe()
    return got


def traffic_traces(conn) -> int:
    return conn.execute("select count(*) from mart.trace where source = 'traffic'").fetchone()[0]


def backlog(conn, stream_name: str = "otlp_spans") -> int:
    from telemetry.rmq import Stream

    s = Stream(os.environ["LTW_AMQP_URL"])
    try:
        tail = s.tail_offset(stream_name)
    finally:
        s.close()
    (nxt,) = conn.execute(
        "select coalesce(max(last_offset) + 1, 0) from ops.stream_commit"
        " where consumer_id = 'lander'"
    ).fetchone()
    return tail - nxt
