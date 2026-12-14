import hashlib
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
from anthropic.types import CacheCreation, Message, TextBlock, Usage
from scripts.drills.common import ROOT, eq
from scripts.drills.pipeline import scratch

from evals import judge
from evals.calibrate import record
from evals.gate import run_gate

NAME = "Judge swapped silently"
SWAPPED = "claude-haiku-5-5"
LABELS = "hs2-val-300-s2"
ITEM = {
    "item_id": "drill-1", "trace_id": b"\x01" * 16, "stratum": "s", "feature": "f", "model": "m",
    "language": "English", "turn_index": 0, "minhash_cluster": 0,
    "messages_json": '[{"role": "user", "parts": [{"type": "text", "content": "hello"}]}]',
    "reference_output_json": "[]",
}  # fmt: skip


def checks(exit_code, status, judgments, judge_calls, fingerprint_rows):
    return [
        eq("exit_code", 3, exit_code),
        eq("eval_run_status", "blocked", status),
        eq("judgments_written", 0, judgments),
        eq("judge_calls_before_block", 1, judge_calls),
        eq("judge_fingerprint_rows", 0, fingerprint_rows),
    ]


class SwappedJudge:
    def __init__(self):
        self.judge_calls = 0
        self.messages = self

    def create(self, **kw):
        if "tools" not in kw:
            self.judge_calls += 1
        usage = Usage(
            input_tokens=10, output_tokens=5, cache_read_input_tokens=0,
            cache_creation_input_tokens=0,
            cache_creation=CacheCreation(ephemeral_5m_input_tokens=0, ephemeral_1h_input_tokens=0),
        )  # fmt: skip
        return Message(
            id="msg_1", type="message", role="assistant", model=SWAPPED, stop_reason="end_turn",
            content=[TextBlock(type="text", text="{}")], usage=usage,
        )  # fmt: skip


def report(fp):
    item = {
        "n": 300, "kappa": 0.8, "kappa_ci": [0.7, 0.9], "judge_pass_rate": 0.7,
        "human_pass_rate": 0.75, "low_prevalence": False, "length_bias": 0.01,
        "length_bias_ci": [-0.05, 0.07], "passed": True,
    }  # fmt: skip
    return {
        "fingerprint": fp, "judge_model": judge.MODEL, "prompt_sha256": "a" * 64,
        "rubric_version": judge.RUBRIC_VERSION, "params": judge.PARAMS,
        "items": dict.fromkeys(judge.ITEMS, item), "position": {"consistency": 0.9},
    }  # fmt: skip


def run(args):
    jv, _ = judge.judge_version()
    client = SwappedJudge()
    with scratch("judge") as s, tempfile.TemporaryDirectory() as tmp:
        data = Path(tmp) / "data"
        data.mkdir()
        pq.write_table(pa.Table.from_pylist([ITEM]), data / "items.parquet")
        sha = hashlib.sha256((data / "items.parquet").read_bytes()).hexdigest()
        s.conn.execute(
            "insert into eval.dataset_version (dataset, version, path, sha256, n_items, sampler,"
            " source_window) values ('drill', 1, %s, %s, 1, '{}', tstzrange(now(), now() + '1 h'))",
            ("data/items.parquet", sha),
        )
        record(s.conn, report(jv.fingerprint), LABELS, datetime.now(UTC))
        code = run_gate(
            s.conn, "drill", 1, "assistant-v1", "assistant-v1", client, rubric=judge.RUBRIC_VERSION,
            label_set=LABELS, evals_root=Path(tmp), budget_usd=1.0,
            log=Path(tmp) / "u.jsonl", out=Path(tmp) / "g.json",
            workers=1,
        )  # fmt: skip
        status = s.rows("select status from eval.run order by started_at limit 1")[0][0]
        judgments = s.rows("select count(*) from eval.judgment")[0][0]
        fp_rows = s.rows((ROOT / "dq/checks/judge_fingerprint.error.sql").read_text())
    return checks(code, status, judgments, client.judge_calls, len(fp_rows))
