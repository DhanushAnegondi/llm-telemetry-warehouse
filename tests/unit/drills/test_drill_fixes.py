import subprocess
from datetime import date
from decimal import Decimal as D
from types import SimpleNamespace

from scripts import drill_price
from scripts.drills import common, lander_crash, pg_down, price
from scripts.drills.common import eq

CSV_RATES = ("9.000000", "30.000000")


def failed(checks):
    return [c.name for c in checks if not c.ok]


def test_report_counts_a_skip_apart_and_never_passes_on_skips_alone(capsys):
    assert common.report("d", [eq("a", 1, 1), common.skip("gold", "needs spark")]) == 0
    assert common.report("d", [common.skip("gold", "needs spark")]) == 1
    out = capsys.readouterr().out
    assert "SKIP d gold: needs spark" in out
    assert "PASS (1 skipped) d: 1/1 checks" in out


class Proc:
    def __init__(self, ends_early):
        self.ends_early, self.waits = ends_early, 0

    def wait(self, timeout=None):
        self.waits += 1
        if self.waits == 1 and not self.ends_early:
            raise subprocess.TimeoutExpired("make", timeout)
        return 0

    def communicate(self, timeout=None):
        return ("run=r turns_sent=5 spans_dropped=0 export_failures=0\n", None)


def replay_with(monkeypatch, ends_early):
    calls = []
    monkeypatch.setattr(common, "start_replay", lambda day: Proc(ends_early))
    rep = common.during_replay(
        "2024-02-17",
        1,
        lambda: calls.append("inject") or "seen",
        lambda: calls.append("restore"),
        1,
    )
    return rep, calls


def test_a_replay_that_ends_before_the_fault_ran_fails_the_drill(monkeypatch):
    rep, calls = replay_with(monkeypatch, ends_early=True)
    assert (rep.sent, rep.injected, calls) == (5, False, [])
    assert failed(common.replay_checks(5, 0, 5, 0, rep.injected)) == ["fault_injected"]
    assert failed(pg_down.checks(rep, 0, 5, 0)) == ["fault_injected"]


def test_a_replay_still_running_at_the_fault_gets_it_and_the_restore(monkeypatch):
    rep, calls = replay_with(monkeypatch, ends_early=False)
    assert (rep.sent, rep.injected, rep.observed, calls) == (5, True, "seen", ["inject", "restore"])
    assert failed(pg_down.checks(rep, 0, 5, 0)) == []


class Conn:
    def __init__(self, row):
        self.row, self.seen = row, []

    def execute(self, query, params=None):
        self.seen.append((query, params))
        return SimpleNamespace(fetchone=lambda: self.row)


def test_trace_counts_are_scoped_to_the_replay_day_and_a_dirty_day_fails():
    conn = Conn((5, D("0.0125")))
    assert common.day_traces(conn, "2024-02-17") == (5, D("0.0125"))
    query, params = conn.seen[0]
    assert "source = 'traffic'" in query and "start_at" in query and params == ("2024-02-17",)
    rep = common.Replay(5, 0, True, None)
    assert failed(pg_down.checks(rep, 3, 5, 0)) == ["day_empty_before_drill"]


def crash(**kw):
    rep = kw.pop("rep", common.Replay(5, 0, True, 2))
    want = dict(base=0, traces=5, lag=0, cost=D("0.5"), clean=D("0.5"), evidence=2)
    want |= dict(listed=["a"], unmanifested=["a"]) | kw
    return failed(
        lander_crash.checks(
            rep, want["base"], want["traces"], want["lag"], want["cost"], want["clean"],
            want["evidence"], want["listed"], want["unmanifested"],
        )
    )  # fmt: skip


def test_lander_crash_wants_a_mid_write_kill_listed_orphans_cost_and_an_empty_backlog():
    assert crash() == []
    assert crash(evidence=0) == ["kill_mid_write"]
    assert crash(listed=[]) == ["landing_orphans_lists_unmanifested_files"]
    assert crash(lag=4) == ["stream_backlog"]
    assert crash(cost=D("0.4")) == ["cost_usd_equals_clean_run"]
    assert crash(rep=common.Replay(5, 0, False, None)) == ["fault_injected"]


def test_price_fails_when_no_day_from_the_15th_was_repriced():
    before = {date(2024, 2, 14): D("40"), date(2024, 2, 15): D("40")}
    assert failed(price.checks(before, before, before, before, 0)) == [
        "days_from_the_15th_repriced"
    ]


def test_the_drill_rates_live_in_drill_price_only():
    assert price.DRILL_IN is drill_price.DRILL_IN and price.DRILL_OUT is drill_price.DRILL_OUT
    assert all(r in drill_price.DRILL_CSV for r in CSV_RATES)
