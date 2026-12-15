import contextlib
import os
import subprocess
import sys
from collections import defaultdict
from decimal import Decimal

from scripts.drill_price import DRILL_FROM, DRILL_IN, DRILL_OUT
from scripts.drills.common import ROOT, dev_conn, docker, eq, over
from scripts.drills.devenv import app_dsn

NAME = "Mid-month price change"
START, END = "2024-02-01", "2024-03-01"
SPLIT = DRILL_FROM
GPT4 = "gpt-4-1106-preview"
TOL = Decimal("0.002")
PER_DAY = (
    "select (hour at time zone 'UTC')::date, model, sum(input_tokens), sum(output_tokens),"
    " sum(cost_usd) from mart.trace where source = 'traffic' and hour >= %s and hour < %s"
    " group by 1, 2"
)


def per_day(rows) -> dict:
    out = defaultdict(Decimal)
    for day, _model, _tin, _tout, cost in rows:
        out[day] += cost
    return dict(out)


def expected_during(rows, split=SPLIT, rate_in=DRILL_IN, rate_out=DRILL_OUT) -> dict:
    out = defaultdict(Decimal)
    for day, model, tin, tout, cost in rows:
        drilled = day >= split and model == GPT4
        out[day] += (tin * rate_in + tout * rate_out) / 10**6 if drilled else cost
    return dict(out)


def checks(before, during, after, expected, drill_priced_after, split=SPLIT, tol=TOL):
    early = [d for d in sorted(before) if d < split and during.get(d) != before[d]]
    late = [d for d in sorted(expected) if d >= split and abs(during.get(d, 0) - expected[d]) > tol]
    undone = [d for d in sorted(before) if after.get(d) != before[d]]
    repriced = [d for d in sorted(before) if d >= split and during.get(d) != before[d]]
    return [
        over("days_from_the_15th_repriced", 0, len(repriced)),
        eq("days_before_the_15th_unchanged", [], early),
        eq("days_from_the_15th_at_the_drill_rate", [], late),
        eq("undo_restores_every_day", [], undone),
        eq("drill_priced_after_undo", 0, drill_priced_after),
    ]


def modeler(*extra, drill=False):
    env = {"PG_DSN": app_dsn("ltw"), **os.environ, "LTW_PRICE_DRILL": "1" if drill else "0"}
    cmd = [sys.executable, "-m", "telemetry", "modeler", "--reprice", "--from", START, "--to", END]
    subprocess.run([*cmd, *extra], check=True, cwd=ROOT, env=env)


def capture(conn):
    rows = conn.execute(PER_DAY, (START, END)).fetchall()
    return rows, per_day(rows)


def drill_priced(conn) -> int:
    return len(conn.execute((ROOT / "dq/checks/drill_priced.error.sql").read_text()).fetchall())


@contextlib.contextmanager
def modeler_stopped():
    docker("stop", "ltw-modeler")
    try:
        yield
    finally:
        docker("start", "ltw-modeler")


def run(args):
    with modeler_stopped(), dev_conn() as conn:
        if args.reprice:
            modeler()
            return [eq("drill_priced_after_undo", 0, drill_priced(conn))]
        rows, before = capture(conn)
        try:
            subprocess.run([sys.executable, "-m", "scripts.drill_price"], check=True, cwd=ROOT)
            modeler(drill=True)
            _, during = capture(conn)
        finally:
            modeler()
        _, after = capture(conn)
        return checks(before, during, after, expected_during(rows), drill_priced(conn))
