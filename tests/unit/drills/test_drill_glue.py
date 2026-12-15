import contextlib
import inspect
from datetime import date
from decimal import Decimal as D
from types import SimpleNamespace

import pyarrow as pa
import pyarrow.parquet as pq
from scripts.drills import (
    common,
    dup_export,
    judge_swap,
    lander_crash,
    late_child,
    modeler_crash,
    pg_down,
    pii,
    price,
    propagation,
    rmq_restart,
)

GPT4 = "gpt-4-1106-preview"


class Router:
    def __init__(self, routes):
        self.routes, self.seen, self.queries = {k: list(v) for k, v in routes.items()}, [], []

    def __call__(self, query):
        self.queries.append(query)
        for key, results in self.routes.items():
            if key in query:
                self.seen.append(key)
                return results.pop(0) if len(results) > 1 else results[0]
        raise AssertionError(f"unrouted query: {query[:70]}")


class Cursor:
    def __init__(self, rows, names=()):
        self.rows, self.description = rows, [SimpleNamespace(name=n) for n in names]

    def __iter__(self):
        return iter(self.rows)

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0]


class Conn:
    def __init__(self, router, columns=()):
        self.router, self.columns = router, columns

    def execute(self, query, params=None):
        return Cursor(self.router(query), self.columns if query.startswith("select *") else ())


class FakeScratch:
    def __init__(self, routes, tails=(), lake=None, payloads=None, columns=()):
        self.router, self.tails, self.lake, self.payloads = (
            Router(routes),
            list(tails),
            lake,
            payloads,
        )
        self.conn = self.owner = Conn(self.router, columns)

    def rows(self, query, params=()):
        return self.router(query)

    def publish(self, bodies):
        return self.tails.pop(0)

    def land(self):
        pass

    def model(self):
        pass


def use(monkeypatch, mod, fake):
    monkeypatch.setattr(mod, "scratch", lambda *a, **k: contextlib.nullcontext(fake))
    return fake


def got(checks):
    return {c.name: c.got for c in checks}


def failed(checks):
    return [c.name for c in checks if not c.ok and not c.skipped]


TOTALS = "max(revision)"


def dup(monkeypatch, second):
    fake = use(
        monkeypatch,
        dup_export,
        FakeScratch({TOTALS: [[(50, D("0.125"), 1)], [second]]}, tails=[51, 101]),
    )
    monkeypatch.setattr(dup_export, "replay_bodies", lambda n, run: [b"x"] * 51)
    return dup_export.run(None), fake


def test_dup_export_reads_the_totals_before_and_after_the_republish_and_reports_the_skip(
    monkeypatch,
):
    checks, fake = dup(monkeypatch, (50, D("0.125"), 1))
    assert fake.router.seen == [TOTALS, TOTALS]
    assert failed(checks) == []
    assert got(checks)["stream_messages_after_republish"] == 101
    assert [c.name for c in checks if c.skipped] == ["gold_has_0_duplicates"]


def test_dup_export_takes_the_after_figures_from_the_second_read(monkeypatch):
    checks, _ = dup(monkeypatch, (51, D("0.1275"), 2))
    assert failed(checks) == [
        "trace_rows_unchanged",
        "cost_usd_unchanged",
        "max_revision_unchanged",
    ]


def crash(monkeypatch, recovered, clean):
    cols = ["trace_id", "closed_at", "cost_usd"]
    routes = {
        "select * from mart.trace": [[], recovered, clean],
        "job_watermark where": [[(0,)]],
        "max(revision)": [[(1,)]],
        "truncate": [[]],
        "delete from": [[]],
    }
    use(monkeypatch, modeler_crash, FakeScratch(routes, tails=[1], columns=cols))
    monkeypatch.setattr(modeler_crash, "replay_bodies", lambda n, run: [])

    def killed(conn, lake):
        raise RuntimeError("killed")

    monkeypatch.setattr(modeler_crash.modeler, "run_pass", killed)
    return modeler_crash.run(None)


def test_modeler_crash_ignores_closed_at_and_compares_the_recovered_table_to_the_clean_one(
    monkeypatch,
):
    a = [(b"\x01", "t1", D("0.1")), (b"\x02", "t1", D("0.2"))]
    same_but_closed_later = [(b"\x01", "t9", D("0.1")), (b"\x02", "t9", D("0.2"))]
    assert failed(crash(monkeypatch, a, same_but_closed_later)) == ["hand_traces_recovered"]
    other_cost = [(b"\x01", "t9", D("0.1")), (b"\x02", "t9", D("0.3"))]
    assert failed(crash(monkeypatch, a, other_cost)) == [
        "hand_traces_recovered",
        "recovered_except_all_clean",
        "clean_except_all_recovered",
    ]


def test_pii_counts_masks_in_the_lake_and_synthetic_values_in_the_payloads(monkeypatch, tmp_path):
    (tmp_path / "spans").mkdir()
    attrs = ['{"redaction.masked.count": 2}', "{}", '{"redaction.masked.count": 1}']
    pq.write_table(pa.table({"attrs_json": attrs}), tmp_path / "spans/a.parquet")
    (tmp_path / "payloads").mkdir()
    texts = ["call **** now", "mail u1@example.test"]
    pq.write_table(pa.table({"content_json": texts}), tmp_path / "payloads/b.parquet")
    fake = use(
        monkeypatch,
        pii,
        FakeScratch({"lander_pii_hits": [[(0,)]]}, lake=tmp_path, payloads=tmp_path),
    )
    monkeypatch.setattr(pii, "scratch_collector", lambda s: contextlib.nullcontext("http://x"))
    monkeypatch.setattr(pii, "OTLPSpanExporter", lambda endpoint: None)
    monkeypatch.setattr(pii.genai, "setup", lambda *a, **k: None)
    monkeypatch.setattr(pii.genai, "shutdown", lambda p: None)
    monkeypatch.setattr(pii, "replay", lambda *a, **k: SimpleNamespace(sent=50, spans_dropped=0))
    monkeypatch.setattr(pii, "stable_tail", lambda s: 1)
    checks = pii.run(None)
    assert fake.router.seen == ["lander_pii_hits"]
    assert got(checks) == {
        "turns_sent": 50,
        "spans_with_collector_mask_count": 2,
        "payload_rows_scanned": 2,
        "pii_leak_hits_on_payloads": 1,
        "lander_pii_hits": 0,
    }


def test_propagation_feeds_the_orphan_rows_the_alert_count_and_the_hourly_cost(monkeypatch):
    routes = {
        "newest": [[("assistant", 1, 4)]],
        "ops.alert": [[(1,)]],
        "n_calls = 0": [[(1,)]],
        "mart.cost_hourly": [[(D("0.0003"),)]],
    }
    fake = use(monkeypatch, propagation, FakeScratch(routes, tails=[1]))
    monkeypatch.setattr(propagation.agent, "answer", lambda *a, **k: None)
    monkeypatch.setattr(propagation.genai, "setup", lambda *a, **k: None)
    monkeypatch.setattr(propagation.genai, "end_of_run", lambda *a: None)
    monkeypatch.setattr(propagation.genai, "shutdown", lambda p: None)
    monkeypatch.setattr(propagation.monitor, "_orphans", lambda rows: [])
    monkeypatch.setattr(propagation.monitor, "apply", lambda *a: [])
    checks = propagation.run(None)
    alert_sql = next(q for q in fake.router.queries if "ops.alert" in q)
    assert "check_id = 'orphan_span_rate'" in alert_sql and "severity = 'page'" in alert_sql
    assert failed(checks) == []
    assert got(checks) == {
        "orphan_spans": 1,
        "orphan_span_rate_pct": 25.0,
        "zero_call_traces": 1,
        "page_alerts_orphan_span_rate": 1,
        "cost_hourly_usd_is_the_two_calls_only": D("0.0003"),
    }


def judge_run(monkeypatch, dq_rows):
    routes = {
        "run_under_uncalibrated_fingerprint": [dq_rows],
        "from eval.run": [[("blocked",)]],
        "from eval.judgment": [[(0,)]],
        "insert into": [[]],
    }
    use(monkeypatch, judge_swap, FakeScratch(routes))
    monkeypatch.setattr(judge_swap, "record", lambda *a: None)

    real = inspect.signature(judge_swap.run_gate)

    def gate(*args, **kw):
        real.bind(*args, **kw)
        client = args[5]
        client.messages.create(model="x")
        return 3

    monkeypatch.setattr(judge_swap, "run_gate", gate)
    return judge_swap.run(None)


def test_judge_swap_counts_the_rows_the_fingerprint_check_returns(monkeypatch):
    checks = judge_run(monkeypatch, [("r1", "fp", "done")])
    assert (
        failed(checks) == ["judge_fingerprint_rows"] and got(checks)["judge_fingerprint_rows"] == 1
    )


def test_judge_swap_feeds_exit_code_run_status_judgments_calls_and_the_dq_rows(monkeypatch):
    checks = judge_run(monkeypatch, [])
    assert failed(checks) == []
    assert got(checks) == {
        "exit_code": 3,
        "eval_run_status": "blocked",
        "judgments_written": 0,
        "judge_calls_before_block": 1,
        "judge_fingerprint_rows": 0,
    }


D14, D15 = date(2024, 2, 14), date(2024, 2, 15)
CALLS = []


def price_run(monkeypatch, during15, args, after15=D("40")):
    def rows(d15):
        return [(D14, GPT4, 10**6, 10**6, D("40")), (D15, GPT4, 10**6, 10**6, d15)]

    router = Router({"group by 1, 2": [rows(D("40")), rows(during15), rows(after15)], "": [[]]})
    monkeypatch.setattr(price, "dev_conn", lambda: contextlib.nullcontext(Conn(router)))
    CALLS.clear()
    monkeypatch.setattr(price, "docker", lambda *a: None)
    monkeypatch.setattr(
        price.subprocess,
        "run",
        lambda cmd, **k: CALLS.append(
            (cmd[-1], k["env"]["LTW_PRICE_DRILL"] if "env" in k else None)
        ),
    )
    return price.run(args)


def test_price_reads_before_during_after_in_that_order_and_expects_the_drill_rate(monkeypatch):
    checks = price_run(monkeypatch, D("39"), SimpleNamespace(reprice=False))
    assert failed(checks) == []
    assert CALLS == [("scripts.drill_price", None), ("2024-03-01", "1"), ("2024-03-01", "0")]
    assert price_run(monkeypatch, D("40"), SimpleNamespace(reprice=False)) and failed(
        price_run(monkeypatch, D("40"), SimpleNamespace(reprice=False))
    ) == ["days_from_the_15th_repriced", "days_from_the_15th_at_the_drill_rate"]


def test_price_takes_the_undone_figures_from_the_third_read(monkeypatch):
    args = SimpleNamespace(reprice=False)
    checks = price_run(monkeypatch, D("39"), args, after15=D("39"))
    assert failed(checks) == ["undo_restores_every_day"]


def test_price_reprice_flag_only_undoes_and_checks_the_drill_rows(monkeypatch):
    checks = price_run(monkeypatch, D("39"), SimpleNamespace(reprice=True))
    assert got(checks) == {"drill_priced_after_undo": 0}
    assert CALLS == [("2024-03-01", "0")]


def test_late_child_diffs_late_spans_against_the_baseline_and_prices_from_the_log(
    monkeypatch, tmp_path
):
    log = tmp_path / "drills" / "u.jsonl"
    usage = '{"input_tokens": 1000, "output_tokens": 100}'

    def produce(log, new_producer, t0_ns, wait_closed):
        log.write_text(f'{{"trace_id": "aa", "usage": {usage}}}\n' * 2)
        wait_closed("aa")
        return "aa"

    router = Router(
        {
            "from mart.trace": [[(1, 1, D("0.00015"), "h")], [(2, 2, D("0.0003"), "h")]],
            "ops.metric": [[(2,)], [(3,)]],
            "mart.cost_hourly": [[(2,)]],
        }
    )
    monkeypatch.setattr(late_child, "dev_conn", lambda: contextlib.nullcontext(Conn(router)))
    monkeypatch.setattr(late_child, "produce", produce)
    checks = late_child.run(SimpleNamespace(log=str(log), settle=0))
    assert failed(checks) == []
    assert got(checks)["late_spans"] == 1 and got(checks)["cost_usd_both_calls"] == D("0.0003")


def test_lander_crash_counts_tmp_files_and_unmanifested_parquet_after_the_kill(
    monkeypatch, tmp_path
):
    (tmp_path / "spans").mkdir()
    for name in ("a.parquet", "b.parquet", "c.parquet.tmp"):
        (tmp_path / "spans" / name).write_bytes(b"x")
    monkeypatch.setenv("LTW_LAKE", str(tmp_path))
    monkeypatch.delenv("LTW_PAYLOADS", raising=False)
    conn = Conn(Router({"landing_file": [[("spans/b.parquet",)]]}))
    assert lander_crash.left_by_the_kill(conn) == (1, ["spans/a.parquet"], ["spans/a.parquet"])


def test_lander_crash_prints_fail_when_the_kill_left_nothing(monkeypatch, capsys):
    rep = common.Replay(5, 0, True, (0, [], []))
    monkeypatch.setattr(lander_crash, "replay_drill", lambda *a: (rep, 0, 5, 0, D("0.5")))
    checks = lander_crash.run(SimpleNamespace(clean_cost="0.5"))
    assert "FAIL kill not mid-write" in capsys.readouterr().out
    assert failed(checks) == ["kill_mid_write"]


def test_the_replay_drills_inject_the_fault_the_table_row_names(monkeypatch):
    for mod, command, hold in (
        (pg_down, ("stop", "ltw-postgres"), 120),
        (rmq_restart, ("restart", "ltw-rabbitmq"), 1),
    ):
        calls, seen = [], {}
        monkeypatch.setattr(mod, "docker", lambda *a, c=calls: c.append(a))
        rep = common.Replay(5, 0, True, None)

        def drill(args, inject, restore, hold, seen=seen, rep=rep):
            seen.update(inject=inject, restore=restore, hold=hold)
            return rep, 0, 5, 0, D(0)

        monkeypatch.setattr(mod, "replay_drill", drill)
        assert failed(mod.run(None)) == []
        seen["inject"]()
        assert calls == [command] and seen["hold"] == hold


def test_replay_drill_baselines_the_day_then_waits_for_the_day_count_and_an_empty_backlog(
    monkeypatch,
):
    router = Router({"mart.trace": [[(0, D(0))], [(5, D("0.5"))]]})
    monkeypatch.setattr(common, "dev_conn", lambda *a: contextlib.nullcontext(Conn(router)))
    monkeypatch.setattr(common, "during_replay", lambda *a: common.Replay(5, 0, True, None))
    monkeypatch.setattr(common, "backlog", lambda conn: 0)
    monkeypatch.setattr(common, "wait_until", lambda probe, want, t: probe())
    args = SimpleNamespace(day="2024-02-17", after=1, hold=None, settle=1)
    rep, base, traces, lag, cost = common.replay_drill(args, None, None, 7)
    assert (base, traces, lag, cost) == (0, 5, 0, D("0.5"))


def test_the_lander_kill_is_a_sigkill_of_ltw_lander_and_returns_what_it_left(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setenv("LTW_LAKE", str(tmp_path))
    monkeypatch.setattr(lander_crash, "docker", lambda *a: calls.append(a))
    monkeypatch.setattr(lander_crash, "KILL_WAIT_S", 0, raising=False)
    monkeypatch.setattr(lander_crash, "dev_conn", lambda: contextlib.nullcontext("conn"))
    monkeypatch.setattr(lander_crash, "left_by_the_kill", lambda conn: (conn, [], []))
    assert lander_crash.kill() == ("conn", [], [])
    assert calls == [("kill", "-s", "KILL", "ltw-lander")]


def test_a_kill_that_never_ran_reports_no_evidence_whatever_the_observation_holds(monkeypatch):
    rep = common.Replay(5, 0, False, (3, ["x"], ["x"]))
    monkeypatch.setattr(lander_crash, "replay_drill", lambda *a: (rep, 0, 5, 0, D("0.5")))
    checks = lander_crash.run(SimpleNamespace(clean_cost="0.5"))
    assert got(checks)["kill_mid_write"] == 0
