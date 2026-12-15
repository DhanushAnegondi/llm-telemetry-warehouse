import os
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

from scripts.drills.devenv import AMQP

ROOT = Path(__file__).resolve().parents[2]
READY_S = 60
SENT = re.compile(r"turns_sent=(\d+) spans_dropped=(\d+) export_failures=(\d+)")


@dataclass(frozen=True)
class Check:
    name: str
    want: object
    got: object
    ok: bool
    skipped: bool = False


class Replay(NamedTuple):
    sent: int
    dropped: int
    injected: bool
    observed: object


def eq(name, want, got) -> Check:
    return Check(name, want, got, want == got)


def over(name, floor, got) -> Check:
    return Check(name, f"> {floor}", got, got > floor)


def skip(name, reason) -> Check:
    return Check(name, "-", reason, True, True)


def report(drill: str, checks: list[Check]) -> int:
    for c in checks:
        if c.skipped:
            print(f"SKIP {drill} {c.name}: {c.got}")
        else:
            print(f"{'PASS' if c.ok else 'FAIL'} {drill} {c.name}: want {c.want} got {c.got}")
    real = [c for c in checks if not c.skipped]
    bad = [c for c in real if not c.ok]
    ok = bool(real) and not bad
    note = f" ({len(checks) - len(real)} skipped)" if len(real) < len(checks) else ""
    print(f"{'PASS' if ok else 'FAIL'}{note} {drill}: {len(real) - len(bad)}/{len(real)} checks")
    return 0 if ok else 1


def replay_checks(sent: int, dropped: int, traces: int, backlog: int, injected: bool):
    return [
        eq("fault_injected", True, injected),
        eq("trace_count_equals_turns_sent", sent, traces),
        eq("spans_dropped", 0, dropped),
        eq("stream_backlog", 0, backlog),
    ]


def replay_drill_checks(rep: Replay, base: int, traces: int, lag: int):
    return [
        eq("day_empty_before_drill", 0, base),
        *replay_checks(rep.sent, rep.dropped, traces, lag, rep.injected),
    ]


def dev_conn(wait_s: float = 0):
    import psycopg
    from scripts.drills.devenv import app_dsn

    dsn = os.environ.get("PG_DSN") or app_dsn("ltw")
    deadline = time.monotonic() + wait_s
    while True:
        try:
            return psycopg.connect(dsn, autocommit=True, connect_timeout=5)
        except psycopg.OperationalError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(1)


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


def during_replay(day: str, after_s: int, inject, restore, hold_s: int) -> Replay:
    proc = start_replay(day)
    injected, seen = False, None
    try:
        proc.wait(timeout=after_s)
    except subprocess.TimeoutExpired:
        injected = True
        try:
            seen = inject()
            try:
                proc.wait(timeout=hold_s)
            except subprocess.TimeoutExpired:
                pass
        finally:
            restore()
    out = proc.communicate(timeout=3600)[0]
    m = SENT.search(out)
    if not m:
        raise RuntimeError(f"replay printed no turns_sent line: {out[-400:]}")
    return Replay(int(m[1]), int(m[2]), injected, seen)


def wait_until(probe, want, timeout_s: int):
    deadline, got = time.monotonic() + timeout_s, probe()
    while got != want and time.monotonic() < deadline:
        time.sleep(5)
        got = probe()
    return got


DAY = (
    "select count(*), coalesce(sum(cost_usd), 0) from mart.trace"
    " where source = 'traffic' and (start_at at time zone 'UTC')::date = %s"
)


def day_traces(conn, day: str) -> tuple:
    return tuple(conn.execute(DAY, (day,)).fetchone())


def backlog(conn, stream_name: str = "otlp_spans") -> int:
    from telemetry.rmq import Stream

    s = Stream(AMQP)
    try:
        tail = s.tail_offset(stream_name)
    finally:
        s.close()
    (nxt,) = conn.execute(
        "select coalesce(max(last_offset) + 1, 0) from ops.stream_commit"
        " where consumer_id = 'lander'"
    ).fetchone()
    return tail - nxt


def replay_drill(args, inject, restore, hold_s: int):
    with dev_conn() as conn:
        base = day_traces(conn, args.day)[0]
    hold = hold_s if args.hold is None else args.hold
    rep = during_replay(args.day, args.after, inject, restore, hold)
    with dev_conn(READY_S) as conn:
        traces = wait_until(lambda: day_traces(conn, args.day)[0], rep.sent, args.settle)
        lag = wait_until(lambda: backlog(conn), 0, args.settle)
        cost = day_traces(conn, args.day)[1]
    return rep, base, traces, lag, cost
