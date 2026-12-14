import json
from datetime import date
from decimal import Decimal as D

import pytest
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult
from scripts.drills import __main__ as cli
from scripts.drills import (
    dup_export,
    judge_swap,
    late_child,
    modeler_crash,
    pii,
    price,
    propagation,
)
from scripts.drills.common import Check, eq, over, replay_checks, report

import genai


def failed(checks):
    return [c.name for c in checks if not c.ok]


def test_report_exits_1_on_one_failed_check_and_on_no_checks(capsys):
    assert report("d", [eq("a", 1, 1), over("b", 1.0, 2.0)]) == 0
    assert report("d", [eq("a", 1, 1), eq("b", 2, 3)]) == 1
    assert report("d", []) == 1
    out = capsys.readouterr().out
    assert "FAIL d b: want 2 got 3" in out and "PASS d: 2/2 checks" in out


def test_over_is_strict():
    assert over("x", 1.0, 1.0) == Check("x", "> 1.0", 1.0, False)


ONE_PASS = (50, D("0.125"), 1)


@pytest.mark.parametrize(
    ("after", "bad"),
    [
        (ONE_PASS, []),
        ((100, D("0.125"), 1), ["trace_rows_unchanged"]),
        ((50, D("0.250"), 1), ["cost_usd_unchanged"]),
        ((50, D("0.125"), 2), ["max_revision_unchanged"]),
    ],
)
def test_duplicate_export_compares_rows_cost_and_revision(after, bad):
    assert failed(dup_export.checks(ONE_PASS, after)) == bad


def crash(rows_after=(), marks=0, recovered=(("a", 1),), clean=(("a", 1),), rev=1):
    return failed(modeler_crash.checks(rows_after, marks, recovered, clean, rev))


def test_modeler_crash_wants_a_rollback_and_a_recovered_table_equal_to_a_clean_one():
    assert crash() == []
    assert crash(rows_after=[("a", 1)]) == ["rows_after_crash"]
    assert crash(marks=1) == ["watermarks_after_crash"]
    assert crash(rev=2) == ["max_revision"]
    assert crash(recovered=[("a", 1), ("b", 1)]) == ["recovered_except_all_clean"]
    assert crash(clean=[("a", 1), ("b", 1)]) == ["clean_except_all_recovered"]


def test_modeler_crash_compares_multisets_so_a_doubled_row_fails():
    assert crash(recovered=[("a", 1), ("a", 1)]) == ["recovered_except_all_clean"]


def test_pii_wants_a_mask_on_every_turn_and_no_hit_anywhere():
    assert failed(pii.checks(50, 50, 22, 0, 0)) == []
    assert failed(pii.checks(50, 49, 22, 0, 0)) == ["spans_with_collector_mask_count"]
    assert failed(pii.checks(50, 50, 0, 0, 0)) == ["payload_rows_scanned"]
    assert failed(pii.checks(50, 50, 22, 1, 0)) == ["pii_leak_hits_on_payloads"]
    assert failed(pii.checks(50, 50, 22, 0, 1)) == ["lander_pii_hits"]
    assert failed(pii.checks(49, 50, 22, 0, 0)) == ["turns_sent"]


def test_propagation_one_orphan_in_four_spans_is_25_percent_and_pages():
    ok = propagation.checks(1, 4, 1, 1, D("0.0003"))
    assert failed(ok) == []
    assert [c.got for c in ok if c.name == "orphan_span_rate_pct"] == [25.0]
    assert failed(propagation.checks(0, 4, 1, 1, D("0.0003"))) == [
        "orphan_spans",
        "orphan_span_rate_pct",
    ]
    assert failed(propagation.checks(1, 4, 0, 1, D("0.0003"))) == ["zero_call_traces"]
    assert failed(propagation.checks(1, 4, 1, 0, D("0.0003"))) == ["page_alerts_orphan_span_rate"]
    assert failed(propagation.checks(1, 4, 1, 1, D("0.0004"))) == [
        "cost_hourly_usd_is_the_two_calls_only"
    ]


def test_judge_swap_wants_exit_3_blocked_no_results_one_call():
    assert failed(judge_swap.checks(3, "blocked", 0, 1, 0)) == []
    assert failed(judge_swap.checks(0, "blocked", 0, 1, 0)) == ["exit_code"]
    assert failed(judge_swap.checks(3, "done", 0, 1, 0)) == ["eval_run_status"]
    assert failed(judge_swap.checks(3, "blocked", 3, 1, 0)) == ["judgments_written"]
    assert failed(judge_swap.checks(3, "blocked", 0, 2, 0)) == ["judge_calls_before_block"]
    assert failed(judge_swap.checks(3, "blocked", 0, 1, 1)) == ["judge_fingerprint_rows"]


D14, D15, D16 = date(2024, 2, 14), date(2024, 2, 15), date(2024, 2, 16)
GPT4 = "gpt-4-1106-preview"
ROWS = [
    (D14, GPT4, 1_000_000, 1_000_000, D("40")),
    (D15, GPT4, 1_000_000, 1_000_000, D("40")),
    (D15, "gpt-3.5-turbo-0125", 1_000_000, 0, D("5")),
    (D16, GPT4, 2_000_000, 0, D("20")),
]


def test_expected_during_reprices_gpt4_from_the_15th_only():
    assert price.per_day(ROWS) == {D14: D("40"), D15: D("45"), D16: D("20")}
    assert price.expected_during(ROWS) == {D14: D("40"), D15: D("44"), D16: D("18")}


def price_failures(during=None, after=None, priced=0):
    before = price.per_day(ROWS)
    want = price.expected_during(ROWS)
    return failed(price.checks(before, during or want, after or before, want, priced))


def test_price_drill_wants_early_days_unchanged_late_days_at_drill_rate_and_a_full_undo():
    assert price_failures() == []
    assert price_failures(during={D14: D("41"), D15: D("44"), D16: D("18")}) == [
        "days_before_the_15th_unchanged"
    ]
    assert price_failures(during={D14: D("40"), D15: D("45"), D16: D("18")}) == [
        "days_from_the_15th_at_the_drill_rate"
    ]
    assert price_failures(during={D14: D("40"), D15: D("43"), D16: D("18")}) == [
        "days_from_the_15th_at_the_drill_rate"
    ]
    assert price_failures(after={D14: D("40"), D15: D("45"), D16: D("19")}) == [
        "undo_restores_every_day"
    ]
    assert price_failures(priced=2) == ["drill_priced_after_undo"]


def test_late_child_wants_revision_2_two_calls_both_priced_and_one_late_span():
    assert failed(late_child.checks(2, 2, D("0.0003"), D("0.0003"), 1)) == []
    assert failed(late_child.checks(1, 1, D("0.00015"), D("0.0003"), 0)) == [
        "revision",
        "n_calls",
        "cost_usd_both_calls",
        "late_spans",
    ]


def test_late_child_prices_only_the_lines_of_its_trace_from_the_usage_log(tmp_path):
    usage = {"input_tokens": 1000, "output_tokens": 100}
    log = tmp_path / "usage.jsonl"
    log.write_text(
        "\n".join(json.dumps({"trace_id": t, "usage": usage}) for t in ("aa", "aa", "bb")) + "\n"
    )
    assert late_child.priced_from_log(log, "aa") == D("0.0003")


class Recorder(SpanExporter):
    def __init__(self, events):
        self.events = events

    def export(self, spans):
        self.events.append(
            ("export", [(s.name, s.context.span_id, s.parent, s.start_time) for s in spans])
        )
        return SpanExportResult.SUCCESS

    def shutdown(self):
        pass


def test_late_child_exports_the_second_call_only_after_the_trace_is_closed(tmp_path):
    events = []
    t0 = 1_700_000_000_000_000_000
    log = tmp_path / "usage.jsonl"
    trace = late_child.produce(
        log,
        lambda: genai.setup("drill", Recorder(events)),
        t0,
        lambda hex_id: events.append(("closed", hex_id)),
    )
    split = [e[0] for e in events].index("closed")
    assert [e[0] for e in events[split:]] == ["closed", "export"]
    early = {n: (sid, par, st) for _, rows in events[:split] for n, sid, par, st in rows}
    assert sorted(early) == ["chat claude-haiku-5-5", "invoke_agent ltw-drill", "ltw.end_of_run"]
    assert events[split] == ("closed", trace)
    ((name, _, parent, start),) = events[split + 1][1]
    root_id, _, root_start = early["invoke_agent ltw-drill"]
    assert name == "chat claude-haiku-5-5" and parent.span_id == root_id
    assert root_start <= start <= early["ltw.end_of_run"][2]
    assert len(log.read_text().splitlines()) == 2
    assert late_child.priced_from_log(log, trace) == D("0.0003")


def test_replay_drills_want_every_turn_a_trace_no_drop_and_no_backlog():
    assert failed(replay_checks(2604, 0, 2604, 0, True)) == []
    assert failed(replay_checks(2604, 0, 2603, 0, True)) == ["trace_count_equals_turns_sent"]
    assert failed(replay_checks(2604, 1, 2604, 0, True)) == ["spans_dropped"]
    assert failed(replay_checks(2604, 0, 2604, 3, True)) == ["stream_backlog"]


@pytest.mark.parametrize("name", ["pg_down", "rmq_restart", "lander_crash"])
def test_a_drill_that_needs_an_argument_refuses_to_start_without_it(name):
    with pytest.raises(SystemExit) as e:
        cli.main([name])
    assert e.value.code == 2
