import json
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
from scripts.drills.devenv import ADMIN_DSN, APP_PASSWORD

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


def payload(n: int, offset: int, attr: str, role: str, text: str, span: int = 0) -> dict:
    msgs = [{"role": role, "parts": [{"type": "text", "content": text}]}]
    return {
        "stream_offset": offset,
        "trace_id": tid(n),
        "span_id": (span or offset).to_bytes(8, "big"),
        "source": "traffic",
        "attr": attr,
        "content_json": json.dumps(msgs),
        "pii_hits": 0,
    }


def land(conn, path: str, first: int) -> None:
    conn.execute(
        "insert into ops.landing_file (kind, source, stream, first_offset, last_offset,"
        " event_hour, path, rows, bytes, wm_end_ns) values ('payloads', 'traffic', 'otlp_spans',"
        " %s, %s, '2024-02-01T10:00:00Z', %s, 1, 1, 0)",
        (first, first, path),
    )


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
    land(admin, str((part / "p.parquet").relative_to(tmp_path)), 10)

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
        assert dv.path == "datasets/it/v1/items.parquet"  # relative to LTW_EVALS (interfaces 8)
        with pytest.raises(ValueError, match="registered"):
            record(conn, replace(dv, sha256="0" * 64), META)
        n, sha, path = conn.execute(
            "select n_items, sha256, path from eval.dataset_version"
        ).fetchone()
        assert (n, sha, path) == (1, dv.sha256, "datasets/it/v1/items.parquet")
        assert (tmp_path / "evals" / path).is_file()


def test_sampler_reads_only_listed_payload_files_in_a_total_order(db, tmp_path):
    admin, app = db
    trace(admin, 1, "2024-02-01T10:00:00Z")
    part = "payloads/source=traffic/event_date=2024-02-01/hour=10"
    (tmp_path / part).mkdir(parents=True)
    i, o = "gen_ai.input.messages", "gen_ai.output.messages"

    def write(name, rows):
        table = pa.Table.from_pylist(rows, schema=PAYLOAD_SCHEMA)
        pq.write_table(table, tmp_path / part / name)

    # one stream offset in two files; file_id 1 is b.parquet, so path order is not file order
    f1 = [payload(1, 10, i, "user", "f1 s9", 9), payload(1, 10, i, "user", "f1 s2", 2)]
    write("b.parquet", [*f1, payload(1, 20, o, "assistant", "f1 out", 1)])
    f2 = [payload(1, 10, i, "user", "f2 s1", 1), payload(1, 20, o, "assistant", "f2 out", 1)]
    write("a.parquet", f2)
    write("c.parquet", [payload(1, 1, i, "user", "unlisted")])  # not in ops.landing_file
    (tmp_path / part / "d.parquet.tmp").write_bytes(b"half a file")
    land(admin, f"{part}/b.parquet", 10)
    land(admin, f"{part}/a.parquet", 11)
    with psycopg.connect(app, autocommit=True) as conn:
        [got] = sample(conn, tmp_path, 10, "it:1", WINDOW)
        # first input = least (offset 10, file 1, span 2); last output = greatest (20, file 2)
        assert "f1 s2" in got.messages_json and "f2 out" in got.reference_output_json
        empty = ("2025-01-01T00:00:00Z", "2025-02-01T00:00:00Z")
        assert sample(conn, tmp_path, 10, "it:1", empty) == []


def test_version_numbers_count_deleted_rows(db):
    from evals.freeze import max_version

    admin, app = db
    for v, deleted in ((1, None), (2, "2026-12-01T00:00:00Z")):
        admin.execute(
            "insert into eval.dataset_version (dataset, version, path, sha256, n_items, sampler,"
            " source_window, deleted_at) values ('it', %s, %s, %s, 1, '{}', tstzrange(%s, %s), %s)",
            (v, f"datasets/it/v{v}/items.parquet", str(v) * 64, *WINDOW, deleted),
        )
    with psycopg.connect(app, autocommit=True) as conn:
        assert (max_version(conn, "it"), max_version(conn, "other")) == (2, 0)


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
        cases = [("old", F, "done"), ("other", G, "done"), ("live", F, "running")]
        for name, fp, status in cases:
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
        conn.execute(  # a newer done run without judgments is never a baseline
            "insert into eval.run (run_id, dataset, version, prompt_version, prompt_sha256,"
            " gen_model, judge_fingerprint, status, started_at, finished_at)"
            " values (%s, 'it', 1, 'v1', 'p', 'claude-haiku-5-5', %s, 'done', %s, %s)",
            (uuid.uuid4(), F, now, datetime(2026, 12, 15, tzinfo=UTC)),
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

    def __init__(
        self, judge_model: str = "claude-sonnet-5-5", judge_text=None, strict: bool = False
    ) -> None:
        self.messages = self
        self.strict = strict  # every rubric item fails a short answer, not only answers_request
        self.judge_model = judge_model
        self.judge_text = judge_text
        self.calls = {"gen": 0, "judge": 0}
        self.requests = []
        self.lock = threading.Lock()

    def create(self, **req):
        if req["model"] == HAIKU:
            one = "exactly one sentence" in req["system"][0]["text"]
            kind, model, text = "gen", HAIKU, "Short." if one else "A full answer. " * 20
        else:
            answer = req["messages"][0]["content"].split("<response>")[1]
            long = len(answer) > 100
            verdict = {"answers_request": long, "correct": long or not self.strict}
            verdict["coherent"] = verdict["correct"]
            text = self.judge_text or json.dumps({"rationale": "r"} | verdict)
            kind, model = "judge", self.judge_model
        with self.lock:
            self.calls[kind] += 1
            self.requests.append((kind, req))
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


def gate_item(n: int, earlier: tuple[str, ...] = ()) -> Item:
    texts = [*earlier, f"question {n}?"]  # alternating turns, user first and last
    msgs = [
        {"role": ("user", "assistant")[k % 2], "parts": [{"type": "text", "content": t}]}
        for k, t in enumerate(texts)
    ]
    return Item(f"{n:032x}", tid(n), "s", "f", "m", "English", 1, json.dumps(msgs), "[]")


def test_gate_harness_end_to_end_with_a_fake_client(db, tmp_path):
    _, app = db
    jv, _ = judge_version("r2")
    now = datetime(2026, 12, 14, tzinfo=UTC)
    kw = {"rubric": "r2", "budget_usd": 15, "log": tmp_path / "usage.jsonl"}
    kw |= {"evals_root": tmp_path / "evals"}
    items = [gate_item(0, ("earlier q", "earlier a"))] + [gate_item(n) for n in range(1, 6)]
    with psycopg.connect(app, autocommit=True) as conn:
        dv = freeze(items, "gt", tmp_path / "evals", META, PATS)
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
        three = [
            {"role": "user", "content": "earlier q"},
            {"role": "assistant", "content": "earlier a"},
            {"role": "user", "content": "question 0?"},
        ]
        assert sum(r["messages"] == three for k, r in c.requests if k == "gen") == 2
        convo = "<conversation>\nuser: earlier q\nassistant: earlier a\n</conversation>"
        judged = [r["messages"][0]["content"] for k, r in c.requests if k == "judge"]
        assert sum(convo in j for j in judged) == 2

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


def test_a_run_with_no_judgments_fails_and_stops_the_gate(db, tmp_path):
    _, app = db
    jv, _ = judge_version("r2")
    with psycopg.connect(app, autocommit=True) as conn:
        dv = freeze([gate_item(n) for n in range(3)], "gt", tmp_path / "evals", META, PATS)
        record(conn, dv, META)
        calibrate.record(
            conn, report(jv.fingerprint, 0.75), "s2", datetime(2026, 12, 14, tzinfo=UTC)
        )
        c = FakeAnthropic(judge_text="not json")  # every judge call fails
        code = run_gate(
            conn,
            "gt",
            1,
            "assistant-v1",
            "assistant-v2-noop",
            c,
            rubric="r2",
            label_set="s2",
            budget_usd=15,
            log=tmp_path / "usage.jsonl",
            out=tmp_path / "g.json",
            evals_root=tmp_path / "evals",
        )
        assert code == 1 and c.calls == {"gen": 3, "judge": 3}  # the candidate never runs
        assert conn.execute("select status from eval.run").fetchall() == [("failed",)]


def test_informational_mode_reports_ungated_deltas_and_still_fails(db, tmp_path, capsys):
    # D-020: no item is gated (kappa 0.3 < 0.7). v1 answers long (judged pass on all 3 items),
    # v2-planted answers in one sentence (fails all 3 under the strict fake): delta -1 on 6 of
    # 6 items, every paired resample is -1, so the CI is [-1, -1]. v2-noop = v1: delta 0, [0, 0].
    _, app = db
    jv, _ = judge_version("r2")
    kw = {"rubric": "r2", "label_set": "s2", "budget_usd": 15, "log": tmp_path / "usage.jsonl"}
    kw |= {"evals_root": tmp_path / "evals"}
    with psycopg.connect(app, autocommit=True) as conn:
        dv = freeze([gate_item(n) for n in range(6)], "gt", tmp_path / "evals", META, PATS)
        record(conn, dv, META)
        now = datetime(2026, 12, 14, tzinfo=UTC)
        calibrate.record(conn, report(jv.fingerprint, 0.3), "s2", now)
        out = tmp_path / "g.json"

        c = FakeAnthropic(strict=True)  # without the flag: fail closed, nothing spent
        assert (
            run_gate(conn, "gt", 1, "assistant-v1", "assistant-v2-planted", c, out=out, **kw) == 1
        )
        assert c.calls == {"gen": 0, "judge": 0} and "mode" not in json.loads(out.read_text())
        assert conn.execute("select count(*) from eval.run").fetchone() == (0,)
        capsys.readouterr()

        c = FakeAnthropic(strict=True)
        code = run_gate(
            conn, "gt", 1, "assistant-v1", "assistant-v2-planted", c, out=out, informational=True,
            **kw,
        )  # fmt: skip
        res = json.loads(out.read_text())
        assert (code, res["verdict"], res["mode"]) == (1, "fail", "informational")
        assert c.calls == {"gen": 12, "judge": 12}
        for k in ("answers_request", "correct", "coherent"):
            item = res["items"][k]
            assert not item["gated"] and item["delta"] == -1 and item["ci"][1] < 0
        printed = capsys.readouterr().out
        assert (
            "verdict fail (no gated item); informational deltas: answers_request -1.000" in printed
        )
        assert "[-1.000, -1.000]" in printed

        c = FakeAnthropic(strict=True)  # the done v1 run is reused as the baseline
        code = run_gate(
            conn, "gt", 1, "assistant-v1", "assistant-v2-noop", c, out=out, informational=True,
            **kw,
        )  # fmt: skip
        res = json.loads(out.read_text())
        assert (code, res["verdict"]) == (1, "fail") and c.calls == {"gen": 6, "judge": 6}
        for k in ("answers_request", "correct", "coherent"):
            item = res["items"][k]
            assert item["delta"] == 0 and item["ci"][0] <= 0 <= item["ci"][1]
