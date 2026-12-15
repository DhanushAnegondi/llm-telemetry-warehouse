import importlib.util
import os
import time
from decimal import Decimal
from pathlib import Path

from scripts.drills.common import (
    ROOT,
    dev_conn,
    docker,
    eq,
    over,
    replay_drill,
    replay_drill_checks,
)

NAME = "Lander crash mid-file"
NEEDS = ("day", "clean_cost")
KILL_WAIT_S = 90
POLL_S = 0.02


def checks(rep, base, traces, lag, cost, clean_cost, evidence, listed, unmanifested):
    return [
        *replay_drill_checks(rep, base, traces, lag),
        eq("cost_usd_equals_clean_run", clean_cost, cost),
        over("kill_mid_write", 0, evidence),
        eq("landing_orphans_lists_unmanifested_files", unmanifested, listed),
    ]


def orphan_rows(conn) -> list[dict]:
    path = ROOT / "dq/checks/landing_orphans.warn.py"
    spec = importlib.util.spec_from_file_location("landing_orphans", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.check(conn)


def left_by_the_kill(conn) -> tuple[int, list[str], list[str]]:
    lake = Path(os.environ["LTW_LAKE"])
    tmp = len(list(lake.rglob("*.tmp")))
    manifest = {
        p for (p,) in conn.execute("select path from ops.landing_file where kind = 'spans'")
    }
    on_disk = {str(p.relative_to(lake)) for p in (lake / "spans").rglob("*.parquet")}
    listed = sorted(
        r["path"]
        for r in orphan_rows(conn)
        if r["rule_id"] == "file_not_in_manifest" and r["kind"] == "spans"
    )
    return tmp, listed, sorted(on_disk - manifest)


def wait_for_write(lake: Path, timeout_s: float) -> None:
    deadline = time.monotonic() + timeout_s
    while not any(lake.rglob("*.tmp")) and time.monotonic() < deadline:
        time.sleep(POLL_S)


def kill():
    wait_for_write(Path(os.environ["LTW_LAKE"]), KILL_WAIT_S)
    docker("kill", "-s", "KILL", "ltw-lander")
    with dev_conn() as conn:
        return left_by_the_kill(conn)


def run(args):
    rep, base, traces, lag, cost = replay_drill(
        args, kill, lambda: docker("start", "ltw-lander"), 30
    )
    tmp, listed, unmanifested = rep.observed if rep.injected else (0, [], [])
    if tmp + len(unmanifested) == 0:
        print("FAIL kill not mid-write: no .tmp and no unmanifested file after the kill")
    return checks(
        rep,
        base,
        traces,
        lag,
        cost,
        Decimal(args.clean_cost),
        tmp + len(unmanifested),
        listed,
        unmanifested,
    )
