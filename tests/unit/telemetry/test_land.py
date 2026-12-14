import os
from pathlib import Path

import pyarrow.parquet as pq
from tests.unit.telemetry.spans import (
    B_CHAT,
    CHAT_A,
    H05,
    H06,
    MSG_A,
    MSG_B,
    ROOT_A,
    TRACE_A,
    S,
    request,
    span,
)

from telemetry import lander, landing, ledger, otlp, pii

PATS = pii.patterns(Path("collector/config.yaml"))
LATER = H06 + 3600 * S
NAME = "otlp_spans-000000000000010-000000000000011.parquet"


def test_two_traces_with_one_duplicate_land_as_hand_counted(tmp_path):
    roots = landing.Roots(tmp_path / "lake", tmp_path / "payloads")
    decoded = [otlp.decode(MSG_A, 10, PATS), otlp.decode(MSG_B, 11, PATS)]
    flush = lander.land(decoded, 10, 11, roots, LATER)
    assert flush.counts == ledger.CommitCounts(
        n_in=2, n_out=2, n_dlq=0, spans_decoded=6, spans_landed=4, spans_dup=1, spans_invalid=1
    )
    assert flush.metrics == {
        "payloads_kept": 3,
        "lander_pii_hits": 1,
        "attr_type_errors": 1,
        "content_not_json": 1,
        "content_mask_repaired": 0,
        "source_other": 0,
    }
    hour05 = "event_date=2024-02-17/hour=05"
    hour06 = "event_date=2024-02-17/hour=06"
    assert [(f.kind, f.source, f.path, f.rows, f.wm_end_ns, f.eor_ns) for f in flush.files] == [
        ("spans", "traffic", f"spans/source=traffic/{hour05}/{NAME}", 2, H05 + 3 * S, None),
        (
            "spans",
            "assistant",
            f"spans/source=assistant/{hour06}/{NAME}",
            2,
            H06 + 5 * S,
            H06 + 5 * S,
        ),
        (
            "payloads",
            "assistant",
            f"payloads/source=assistant/{hour06}/{NAME}",
            3,
            H06 + 5 * S,
            H06 + 5 * S,
        ),
    ]
    traffic = pq.read_table(roots.lake / flush.files[0].path).to_pylist()
    assert [(r["span_id"], r["stream_offset"]) for r in traffic] == [(ROOT_A, 10), (CHAT_A, 10)]
    payload = pq.read_table(roots.payloads / flush.files[2].path).to_pylist()
    assert "bob@example.com" not in str(payload)
    assert [r["pii_hits"] for r in payload] == [1, 0, 0]
    assert sorted(p.name for p in (roots.lake / "spans").rglob("*")) == sorted(
        [
            "source=traffic",
            "source=assistant",
            "event_date=2024-02-17",
            "event_date=2024-02-17",
            "hour=05",
            "hour=06",
            NAME,
            NAME,
        ]
    )


def test_watermark_caps_end_ns_at_landed_at_plus_300_s(tmp_path):
    roots = landing.Roots(tmp_path / "lake", tmp_path / "payloads")
    flush = lander.land([otlp.decode(MSG_A, 10, PATS)], 10, 10, roots, H05)
    assert [f.wm_end_ns for f in flush.files] == [H05 + 3 * S]
    flush = lander.land([otlp.decode(MSG_A, 10, PATS)], 10, 10, roots, H05 - 299 * S)
    assert [f.wm_end_ns for f in flush.files] == [H05 + 1 * S]


def test_duplicates_keep_one_payload_set_from_the_landed_occurrence(tmp_path):
    roots = landing.Roots(tmp_path / "lake", tmp_path / "payloads")
    twice = request(("assistant", [B_CHAT, B_CHAT]))
    flush = lander.land(
        [otlp.decode(twice, 11, PATS), otlp.decode(MSG_B, 12, PATS)], 11, 12, roots, LATER
    )
    assert (flush.counts.spans_landed, flush.counts.spans_dup) == (3, 2)
    payload = pq.read_table(roots.payloads / flush.files[-1].path).to_pylist()
    assert [r["stream_offset"] for r in payload] == [11, 11, 11]


def test_a_later_kept_copy_of_an_unkept_span_adds_no_payload(tmp_path):
    roots = landing.Roots(tmp_path / "lake", tmp_path / "payloads")
    toxic = span(
        TRACE_A, CHAT_A, "chat", H05, H05, {"app.toxic": True, "gen_ai.output.messages": "[]"}
    )
    later = request(("traffic", [toxic]))
    flush = lander.land(
        [otlp.decode(MSG_A, 11, PATS), otlp.decode(later, 12, PATS)], 11, 12, roots, LATER
    )
    assert flush.metrics["payloads_kept"] == 0
    assert [f.kind for f in flush.files] == ["spans"]


def test_eor_is_capped_like_the_watermark(tmp_path):
    roots = landing.Roots(tmp_path / "lake", tmp_path / "payloads")
    flush = lander.land([otlp.decode(MSG_B, 11, PATS)], 11, 11, roots, H06 - 299 * S)
    assistant = {(f.wm_end_ns, f.eor_ns) for f in flush.files if f.source == "assistant"}
    assert assistant == {(H06 + 1 * S, H06 + 1 * S)}


def test_two_writers_of_one_range_in_one_lake_leave_one_valid_file(tmp_path, monkeypatch):
    roots = landing.Roots(tmp_path / "lake", tmp_path / "payloads")
    spans = otlp.decode(MSG_A, 10, PATS).spans
    real = os.replace

    def zombie_writes_first(src, dst):
        monkeypatch.setattr(os, "replace", real)
        landing.write_files(spans, [], roots, 10, 10, LATER)
        real(src, dst)

    monkeypatch.setattr(os, "replace", zombie_writes_first)
    [f] = landing.write_files(spans, [], roots, 10, 10, LATER)
    assert [p.name for p in (roots.lake / f.path).parent.iterdir()] == [Path(f.path).name]
    assert [r["span_id"] for r in pq.read_table(roots.lake / f.path).to_pylist()] == [
        ROOT_A,
        CHAT_A,
    ]
