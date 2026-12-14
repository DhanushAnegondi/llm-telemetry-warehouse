import json
import os
import re
import threading
import uuid
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from anthropic.types import Message, TextBlock, Usage

from evals import Item, calibrate
from evals.dedup import dedup
from evals.freeze import freeze, record
from evals.gate import find_baseline, gate, load_kappas, load_run, run_gate
from evals.judge import judge_version
from evals.sample import redact, sample
from telemetry.landing import PAYLOAD_SCHEMA

psycopg = pytest.importorskip("psycopg")
sql = psycopg.sql
make_conninfo = psycopg.conninfo.make_conninfo

pytestmark = pytest.mark.integration

ADMIN_DSN = os.environ.get(
    "LTW_TEST_ADMIN_DSN", "postgresql://ltw_admin:ltw_dev_admin@127.0.0.1:55432/ltw"
)
APP_PASSWORD = os.environ.get("LTW_APP_PASSWORD") or "ltw_dev_app"
MIGRATIONS = sorted((Path(__file__).parents[2] / "sql/migrations").glob("*.sql"))
PATS = [re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")]
WINDOW = ("2024-02-01T00:00:00Z", "2024-03-01T00:00:00Z")
META = {"sampler": {"seed": "it:1"}, "source_window": list(WINDOW)}
TEXT = "please explain how a heat pump moves heat from the cold outside air into a warm house"
F, G = "f" * 64, "e" * 64
HAIKU = "claude-haiku-5-5"


@pytest.fixture
def db():
    name = f"ltw_m110_{uuid.uuid4().hex[:10]}"
    with psycopg.connect(ADMIN_DSN, autocommit=True, connect_timeout=3) as admin:
        admin.execute(sql.SQL("create database {}").format(sql.Identifier(name)))
        try:
            with psycopg.connect(make_conninfo(ADMIN_DSN, dbname=name), autocommit=True) as conn:
                for migration in MIGRATIONS:
                    conn.execute(migration.read_text())
                app = make_conninfo(ADMIN_DSN, dbname=name, user="ltw_app", password=APP_PASSWORD)
                yield conn, app
        finally:
            admin.execute(sql.SQL("drop database {} with (force)").format(sql.Identifier(name)))


def tid(n: int) -> bytes:
    return n.to_bytes(16, "big")


def trace(conn, n: int, start: str, language: str = "English", kept: bool = True) -> None:
    conn.execute(
        "insert into mart.trace (trace_id, source, start_at, end_at, feature, tenant,"
        " prompt_version, turn_index, language, redacted, provider, model, n_spans, n_calls,"
        " n_tools, n_errors, orphan_spans, depth, input_tokens, output_tokens,"
        " cache_read_tokens, cache_write_tokens, max_call_output_tokens, cost_usd,"
        " unpriced_calls, drill_priced, usage_source, payload_kept, first_file_id, last_file_id)"
        " values (%s, 'traffic', %s, %s, 'wildchat-gpt35', 't', 'v', 2, %s, false, 'openai',"
        " 'gpt-3.5-turbo-0125', 1, 1, 0, 0, 0, 1, 10, 46, 0, 0, 46, 0.0001, 0, false, 'x', %s,"
        " 1, 1)",
        (tid(n), start, start, language, kept),
    )


def payload(n: int, offset: int, attr: str, role: str, text: str) -> dict:
    msgs = [{"role": role, "parts": [{"type": "text", "content": text}]}]
    return {
        "stream_offset": offset,
        "trace_id": tid(n),
        "span_id": offset.to_bytes(8, "big"),
        "source": "traffic",
        "attr": attr,
        "content_json": json.dumps(msgs),
        "pii_hits": 0,
    }


def test_sample_redact_dedup_freeze_and_register_a_version(db, tmp_path):
    admin, app = db
    trace(admin, 1, "2024-02-01T10:00:00Z")
    trace(admin, 2, "2024-02-01T10:05:00Z")  # near-duplicate user text of trace 1
    trace(admin, 3, "2024-02-01T10:06:00Z", language="French")
    trace(admin, 4, "2024-02-01T10:07:00Z", kept=False)
    trace(admin, 5, "2024-03-01T00:00:00Z")  # outside the window
    rows = [
        payload(1, 10, "gen_ai.input.messages", "user", TEXT),
        payload(1, 11, "gen_ai.output.messages", "assistant", "write to ops@example.com"),
        payload(1, 16, "gen_ai.input.messages", "tool", "second call: tool result"),
        payload(2, 12, "gen_ai.input.messages", "user", TEXT.upper() + " please"),
        payload(2, 13, "gen_ai.output.messages", "assistant", "a heat pump ..."),
        payload(3, 14, "gen_ai.input.messages", "user", "bonjour"),
        payload(3, 15, "gen_ai.output.messages", "assistant", "salut"),
    ]
    part = tmp_path / "payloads/source=traffic/event_date=2024-02-01/hour=10"
    part.mkdir(parents=True)
    pq.write_table(pa.Table.from_pylist(rows, schema=PAYLOAD_SCHEMA), part / "p.parquet")

    with psycopg.connect(app, autocommit=True) as conn:
        items = sample(conn, tmp_path, 10, "it:1", WINDOW)
        assert [i.trace_id for i in items] == [tid(1), tid(2)]
        assert "tool result" not in items[0].messages_json  # the first call's input
        items, hits = redact(items, PATS)
        assert hits == 1 and "example.com" not in items[0].reference_output_json
        kept = dedup(items)
        assert [i.trace_id for i in kept] == [tid(1)]
        dv = freeze(kept, "it", tmp_path / "evals", META, PATS)
        record(conn, dv, META)
        record(conn, dv, META)  # same version, same hash: a no-op
        with pytest.raises(ValueError, match="registered"):
            record(conn, replace(dv, sha256="0" * 64), META)
        n, sha = conn.execute("select n_items, sha256 from eval.dataset_version").fetchone()
        assert (n, sha) == (1, dv.sha256)


def report(fp: str, kappa: float) -> dict:
    item = {
        "n": 300,
        "kappa": kappa,
        "kappa_ci": [kappa - 0.1, kappa + 0.1],
        "judge_pass_rate": 0.7,
        "human_pass_rate": 0.75,
        "low_prevalence": False,
        "length_bias": 0.01,
        "length_bias_ci": [-0.05, 0.07],
        "passed": kappa >= 0.7,
    }
    return {
        "fingerprint": fp,
        "judge_model": "claude-sonnet-5-5",
        "prompt_sha256": "a" * 64,
        "rubric_version": "r1",
        "params": {"effort": "low"},
        "items": dict.fromkeys(("answers_request", "correct", "coherent"), item),
        "position": {"consistency": 0.9},
    }


def test_baseline_reuse_needs_the_same_fingerprint_and_status_done(db, tmp_path):
    _, app = db
    now = datetime(2026, 12, 14, tzinfo=UTC)
    with psycopg.connect(app, autocommit=True) as conn:
        conn.execute(
            "insert into eval.dataset_version (dataset, version, path, sha256, n_items, sampler,"
            " source_window) values ('it', 1, '/x', %s, 2, '{}', tstzrange(%s, %s))",
            ("1" * 64, *WINDOW),
        )
        calibrate.record(conn, report(F, 0.75), "hs2-val-300-s1", now)
        calibrate.record(conn, report(G, 0.9), "hs2-val-300-s1", now)
        runs = {}
        for name, fp, status in [("old", F, "done"), ("other", G, "done"), ("live", F, "running")]:
            runs[name] = uuid.uuid4()
            conn.execute(
                "insert into eval.run (run_id, dataset, version, prompt_version, prompt_sha256,"
                " gen_model, judge_fingerprint, status, started_at, finished_at)"
                " values (%s, 'it', 1, 'v1', 'p', 'claude-haiku-5-5', %s, %s, %s, %s)",
                (runs[name], fp, status, now, now if status == "done" else None),
            )
            for item in ("i1", "i2"):
                for k in ("answers_request", "correct", "coherent"):
                    conn.execute(
                        "insert into eval.judgment (run_id, item_id, rubric_item, pass)"
                        " values (%s, %s, %s, true)",
                        (runs[name], item, k),
                    )
        assert find_baseline(conn, "it", 1, "p", "claude-haiku-5-5", F) == str(runs["old"])
        assert find_baseline(conn, "it", 1, "p", "claude-haiku-5-5", "d" * 64) is None
        assert load_kappas(conn, F, "hs2-val-300-s1") == dict.fromkeys(
            ("answers_request", "correct", "coherent"), 0.75
        )
        base = load_run(conn, runs["old"])
        assert base.judgments == {
            i: dict.fromkeys(report(F, 0)["items"], True) for i in ("i1", "i2")
        }
        assert gate(base, base, F, load_kappas(conn, F, "hs2-val-300-s1"))["verdict"] == "pass"


class FakeAnthropic:
    """Real SDK response types (model_construct). Haiku generates: one sentence when the system
    prompt asks for it, else a long answer. The judge passes answers_request for long answers."""

    def __init__(self, judge_model: str = "claude-sonnet-5-5") -> None:
        self.messages = self
        self.judge_model = judge_model
        self.calls = {"gen": 0, "judge": 0}
        self.lock = threading.Lock()

    def create(self, **req):
        if req["model"] == HAIKU:
            one = "exactly one sentence" in req["system"][0]["text"]
            kind, model, text = "gen", HAIKU, "Short." if one else "A full answer. " * 20
        else:
            answer = req["messages"][0]["content"].split("<response>")[1]
            verdict = {"answers_request": len(answer) > 100, "correct": True, "coherent": True}
            kind, model, text = "judge", self.judge_model, json.dumps({"rationale": "r"} | verdict)
        with self.lock:
            self.calls[kind] += 1
        return Message.model_construct(
            id="msg_1",
            type="message",
            role="assistant",
            model=model,
            content=[TextBlock.model_construct(type="text", text=text, citations=None)],
            stop_reason="end_turn",
            stop_sequence=None,
            usage=Usage.model_construct(
                input_tokens=100,
                output_tokens=50,
                cache_read_input_tokens=0,
                cache_creation_input_tokens=0,
            ),
        )


def gate_item(n: int) -> Item:
    msgs = [{"role": "user", "parts": [{"type": "text", "content": f"question {n}?"}]}]
    return Item(f"{n:032x}", tid(n), "s", "f", "m", "English", 1, json.dumps(msgs), "[]")


def test_gate_harness_end_to_end_with_a_fake_client(db, tmp_path):
    _, app = db
    jv, _ = judge_version("r2")
    now = datetime(2026, 12, 14, tzinfo=UTC)
    kw = {"rubric": "r2", "budget_usd": 15, "log": tmp_path / "usage.jsonl"}
    with psycopg.connect(app, autocommit=True) as conn:
        dv = freeze([gate_item(n) for n in range(6)], "gt", tmp_path / "evals", META, PATS)
        record(conn, dv, META)
        calibrate.record(conn, report(jv.fingerprint, 0.75), "s2", now)

        c = FakeAnthropic()  # no calibration under this label set: fail closed before any call
        assert (
            run_gate(
                conn,
                "gt",
                1,
                "assistant-v1",
                "assistant-v2-noop",
                c,
                label_set="none",
                out=tmp_path / "g0.json",
                **kw,
            )
            == 1
        )
        assert c.calls == {"gen": 0, "judge": 0}

        c = FakeAnthropic()
        assert (
            run_gate(
                conn,
                "gt",
                1,
                "assistant-v1",
                "assistant-v2-planted",
                c,
                label_set="s2",
                out=tmp_path / "g1.json",
                **kw,
            )
            == 1
        )
        assert c.calls == {"gen": 6 * 2, "judge": 6 * 2}
        res = json.loads((tmp_path / "g1.json").read_text())
        assert (res["baseline"], res["candidate"], res["verdict"]) == (
            "assistant-v1",
            "assistant-v2-planted",
            "fail",
        )
        assert res["items"]["answers_request"]["delta"] == -1

        c = FakeAnthropic()  # the done v1 run under the same fingerprint is reused
        assert (
            run_gate(
                conn,
                "gt",
                1,
                "assistant-v1",
                "assistant-v2-noop",
                c,
                label_set="s2",
                out=tmp_path / "g2.json",
                **kw,
            )
            == 0
        )
        assert c.calls == {"gen": 6, "judge": 6}
        assert json.loads((tmp_path / "g2.json").read_text())["baseline_run"] == res["baseline_run"]

        c = FakeAnthropic(judge_model="claude-sonnet-5")  # judge swapped silently
        assert (
            run_gate(
                conn,
                "gt",
                1,
                "assistant-v1",
                "assistant-v2-noop",
                c,
                label_set="s2",
                out=tmp_path / "g3.json",
                **kw,
            )
            == 3
        )
        status = conn.execute("select status, count(*) from eval.run group by 1 order by 1")
        assert dict(status.fetchall()) == {"blocked": 1, "done": 3}
