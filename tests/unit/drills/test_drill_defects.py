import contextlib
from decimal import Decimal as D
from types import SimpleNamespace

from scripts.drills import late_child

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
