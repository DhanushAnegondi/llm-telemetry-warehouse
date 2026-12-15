import contextlib
import subprocess
from datetime import date
from decimal import Decimal as D
from types import SimpleNamespace

from scripts.drills import late_child, price

from telemetry import otlp


class Row:
    def __init__(self, row):
        self.row = row

    def fetchone(self):
        return self.row


class Recorder:
    def __init__(self, answers):
        self.answers, self.params = answers, {}

    def execute(self, query, params=None):
        for key, row in self.answers.items():
            if key in query:
                self.params[key] = params
                return Row(row)
        raise AssertionError(f"unrouted query: {query[:70]}")


def test_late_child_reads_the_hour_under_the_source_the_lander_files_its_service_name_in(
    monkeypatch, tmp_path
):
    conn = Recorder(
        {
            "from mart.trace": (2, 2, D("0.0003"), "h"),
            "ops.metric": (0,),
            "mart.cost_hourly": (2,),
        }
    )
    monkeypatch.setattr(late_child, "dev_conn", lambda: contextlib.nullcontext(conn))

    def produce(log, new_producer, t0_ns, wait_closed):
        log.write_text(
            '{"trace_id": "aa", "usage": {"input_tokens": 1000, "output_tokens": 100}}\n'
        )
        return "aa"

    monkeypatch.setattr(late_child, "produce", produce)
    late_child.run(SimpleNamespace(log=str(tmp_path / "u.jsonl"), settle=0))
    assert late_child.SOURCE not in otlp.SOURCES
    assert conn.params["mart.cost_hourly"] == ("other", "h")


GPT4 = "gpt-4-1106-preview"


def price_events(monkeypatch, args, fail_at=None):
    events = []
    rows = [(date(2024, 2, 15), GPT4, 10**6, 10**6, D("40"))]
    conn = SimpleNamespace(execute=lambda q, p=None: SimpleNamespace(fetchall=lambda: rows))
    monkeypatch.setattr(price, "dev_conn", lambda: contextlib.nullcontext(conn))
    monkeypatch.setattr(price, "drill_priced", lambda c: 0)
    monkeypatch.setattr(price, "docker", lambda *a: events.append(("docker", *a)), raising=False)

    def run(cmd, **kw):
        events.append(("run", cmd[-1], kw.get("env", {}).get("LTW_PRICE_DRILL")))
        if fail_at == len(events):
            raise subprocess.CalledProcessError(4, cmd)

    monkeypatch.setattr(price.subprocess, "run", run)
    return events


def test_price_stops_the_modeler_loop_before_every_reprice_and_starts_it_after_the_undo(
    monkeypatch,
):
    events = price_events(monkeypatch, SimpleNamespace(reprice=False))
    price.run(SimpleNamespace(reprice=False))
    stop, start = ("docker", "stop", "ltw-modeler"), ("docker", "start", "ltw-modeler")
    assert events == [
        stop,
        ("run", "scripts.drill_price", None),
        ("run", "2024-03-01", "1"),
        ("run", "2024-03-01", "0"),
        start,
    ]


def test_price_starts_the_modeler_again_when_the_drill_reprice_fails(monkeypatch):
    events = price_events(monkeypatch, SimpleNamespace(reprice=False), fail_at=3)
    with contextlib.suppress(subprocess.CalledProcessError):
        price.run(SimpleNamespace(reprice=False))
    assert events[0] == ("docker", "stop", "ltw-modeler")
    assert events[-1] == ("docker", "start", "ltw-modeler")
    assert ("run", "2024-03-01", "0") in events


def test_price_undo_flag_also_runs_with_the_modeler_stopped(monkeypatch):
    events = price_events(monkeypatch, SimpleNamespace(reprice=True))
    price.run(SimpleNamespace(reprice=True))
    assert events == [
        ("docker", "stop", "ltw-modeler"),
        ("run", "2024-03-01", "0"),
        ("docker", "start", "ltw-modeler"),
    ]
