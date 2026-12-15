import json
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest
from google.protobuf.message import DecodeError
from tests.unit.telemetry.spans import (
    CHAT_A,
    CHAT_B,
    GARBAGE,
    H05,
    H06,
    MSG_A,
    MSG_B,
    ROOT_A,
    SCHEMA_URL,
    TRACE_A,
    TRACE_B,
    S,
    request,
    span,
)

from telemetry import otlp, pii
from telemetry.cost import Price
from telemetry.trace import COLUMNS, build
from telemetry.trace import SpanRow as TraceSpan

PATS = pii.patterns(Path("collector/config.yaml"))


def test_decode_types_columns_drops_a_bad_id_and_counts():
    d = otlp.decode(MSG_A, 10, PATS)
    root = otlp.SpanRow(
        stream_offset=10,
        trace_id=TRACE_A,
        span_id=ROOT_A,
        parent_span_id=None,
        name="chat_turn",
        kind=2,
        start_ns=H05,
        end_ns=H05 + 3 * S,
        status_code=0,
        source="traffic",
        replay_run=None,
        schema_url=SCHEMA_URL,
        feature="wildchat-gpt35",
        attrs_json='{"alpha.flag":true,"zeta.extra":5}',
    )
    chat = otlp.SpanRow(
        stream_offset=10,
        trace_id=TRACE_A,
        span_id=CHAT_A,
        parent_span_id=ROOT_A,
        name="chat gpt-3.5-turbo-0125",
        kind=3,
        start_ns=H05,
        end_ns=H05 + 2 * S,
        status_code=0,
        source="traffic",
        replay_run=None,
        schema_url=SCHEMA_URL,
        operation="chat",
        provider="openai",
        request_model="gpt-3.5-turbo-0125",
        input_tokens=105,
        output_tokens=46,
        turn_index=2,
        language="English",
        toxic=False,
        redacted=False,
        content_bytes=11,
    )
    assert d.spans == [root, chat]
    assert d.payloads == []
    assert d.counts == {"spans_decoded": 3, "spans_invalid": 1, "attr_type_errors": 1}


def test_decode_splits_kept_content_masks_the_planted_email_and_counts_non_json():
    d = otlp.decode(MSG_B, 11, PATS)
    assert [(s.span_id, s.source, s.payload_kept, s.content_bytes) for s in d.spans] == [
        (CHAT_B, "assistant", True, 41),
        (bytes.fromhex("0d" * 8), "assistant", True, 0),
        (CHAT_A, "traffic", False, 11),
    ]
    assert d.payloads == [
        otlp.PayloadRow(
            11,
            TRACE_B,
            CHAT_B,
            "assistant",
            "gen_ai.input.messages",
            '[{"role":"user","parts":[{"type":"text","content":"mail **** please"}]}]',
            1,
            H06,
        ),
        otlp.PayloadRow(
            11,
            TRACE_B,
            CHAT_B,
            "assistant",
            "gen_ai.output.messages",
            '[{"role":"assistant","parts":[{"type":"text","content":"done"}]}]',
            0,
            H06,
        ),
        otlp.PayloadRow(
            11,
            TRACE_B,
            CHAT_B,
            "assistant",
            "gen_ai.system_instructions",
            '"be brief {"',
            0,
            H06,
        ),
    ]
    assert d.counts == {"spans_decoded": 3, "content_not_json": 1}


def test_decode_raises_on_an_undecodable_body():
    with pytest.raises(DecodeError):
        otlp.decode(GARBAGE, 12, PATS)


@pytest.mark.parametrize(
    ("change", "kept"),
    [
        ({}, False),
        ({"source": "assistant"}, True),
        ({"status_code": 2}, True),
        ({"redacted": True}, True),
        ({"toxic": True}, True),
        ({"output_tokens": 1017}, False),
        ({"output_tokens": 1018}, True),
        ({"turn_index": 7}, False),
        ({"turn_index": 8}, True),
        ({"language": "Russian"}, True),
    ],
)
def test_keep_payload_rules_on_the_sample_trace_with_bucket_30(change, kept):
    chat = otlp.SpanRow(
        stream_offset=10,
        trace_id=TRACE_A,
        span_id=CHAT_A,
        parent_span_id=ROOT_A,
        name="chat",
        kind=3,
        start_ns=H05,
        end_ns=H05,
        status_code=0,
        source="traffic",
        replay_run=None,
        schema_url=SCHEMA_URL,
        output_tokens=46,
        turn_index=2,
        language="English",
        toxic=False,
        redacted=False,
    )
    assert otlp.keep_payload(replace(chat, **change)) is kept


def test_a_parent_span_id_of_the_wrong_length_is_an_invalid_span_and_its_sibling_lands():
    bad = span(TRACE_A, CHAT_A, "chat", H05, H05, parent=b"\x01" * 4)
    good = span(TRACE_A, ROOT_A, "chat_turn", H05, H05)
    d = otlp.decode(request(("traffic", [bad, good])), 12, PATS)
    assert [s.span_id for s in d.spans] == [ROOT_A]
    assert d.counts == {"spans_decoded": 2, "spans_invalid": 1}


def test_all_zero_parent_span_id_is_a_root():
    body = request(("traffic", [span(TRACE_A, ROOT_A, "chat_turn", H05, H05, parent=bytes(8))]))
    assert [s.parent_span_id for s in otlp.decode(body, 12, PATS).spans] == [None]


def masked_like_the_collector(text: str) -> str:
    raw = json.dumps([{"parts": [{"type": "text", "content": text}]}], separators=(",", ":"))
    return pii.scan(raw, PATS)[0]


@pytest.mark.parametrize(
    ("text", "kept"),
    [
        ("hi\nbob@example.com", "hi****"),
        ("é 555-123-4567", "****"),
        ("a\\bob@example.com and\nbob@example.com", "a\\**** and****"),
    ],
)
def test_a_mask_that_ate_a_json_escape_still_lands_structured_content(text, kept):
    attr = masked_like_the_collector(text)
    with pytest.raises(ValueError, match="escape"):
        json.loads(attr)
    body = request(
        (
            "assistant",
            [span(TRACE_A, ROOT_A, "chat", H05, H05 + S, {"gen_ai.input.messages": attr})],
        )
    )
    d = otlp.decode(body, 3, PATS)
    assert d.counts == {"spans_decoded": 1, "content_mask_repaired": 1}
    assert json.loads(d.payloads[0].content_json) == [
        {"parts": [{"type": "text", "content": kept}]}
    ]


def test_a_mask_that_split_a_surrogate_pair_lands_as_content_not_json():
    attr = '[{"parts":[{"type":"text","content":"call \\ud83d\\udcf****"}]}]'
    body = request(
        (
            "assistant",
            [span(TRACE_A, ROOT_A, "chat", H05, H05 + S, {"gen_ai.input.messages": attr})],
        )
    )
    d = otlp.decode(body, 3, PATS)
    assert d.counts == {"spans_decoded": 1, "content_not_json": 1}
    assert json.loads(d.payloads[0].content_json) == attr


CURRENT_WRITE = "gen_ai.usage.cache_write.input_tokens"
DEPRECATED_WRITE = "gen_ai.usage.cache_creation.input_tokens"
HAIKU_PRICE = Price(
    1,
    "anthropic",
    "claude-haiku-5-5",
    0,
    0,
    None,
    Decimal("0.1"),
    Decimal("0.5"),
    Decimal("0.01"),
    Decimal("0.125"),
)


def haiku_call(attrs: dict) -> otlp.SpanRow:
    base = {
        "gen_ai.operation.name": "chat",
        "gen_ai.provider.name": "anthropic",
        "gen_ai.response.model": "claude-haiku-5-5",
    }
    chat = span(TRACE_A, CHAT_A, "chat claude-haiku-5-5", H05, H05 + S, base | attrs)
    (row,) = otlp.decode(request(("assistant", [chat])), 1, PATS).spans
    return row


def priced(row: otlp.SpanRow):
    return build([TraceSpan(**{c: getattr(row, c) for c in COLUMNS})], [HAIKU_PRICE])


@pytest.mark.parametrize("spelling", [CURRENT_WRITE, DEPRECATED_WRITE])
def test_cache_write_under_either_spelling_prices_to_the_hand_derived_cost(spelling):
    usage = {"gen_ai.usage.input_tokens": 1100, "gen_ai.usage.output_tokens": 10, spelling: 1000}
    result = priced(haiku_call(usage))
    assert result.row["cache_write_tokens"] == 1000
    assert result.row["cost_usd"] == Decimal("0.00014")
    assert (result.row["unpriced_calls"], result.bad_usage_calls) == (0, 0)


@pytest.mark.parametrize("spelling", [CURRENT_WRITE, DEPRECATED_WRITE])
def test_cache_write_above_input_under_either_spelling_is_unpriced_and_counted(spelling):
    usage = {"gen_ai.usage.input_tokens": 100, "gen_ai.usage.output_tokens": 10, spelling: 1000}
    result = priced(haiku_call(usage))
    assert result.row["cost_usd"] == 0
    assert (result.row["unpriced_calls"], result.bad_usage_calls) == (1, 1)


@pytest.mark.parametrize(
    "order", [(CURRENT_WRITE, DEPRECATED_WRITE), (DEPRECATED_WRITE, CURRENT_WRITE)]
)
def test_the_official_spelling_wins_when_a_span_carries_both(order):
    values = {CURRENT_WRITE: 1000, DEPRECATED_WRITE: 5}
    assert haiku_call({k: values[k] for k in order}).cache_write_tokens == 1000


@pytest.mark.parametrize(
    ("depth", "counts", "content_bytes", "content_json"),
    [
        (100, {"spans_decoded": 1}, 0, "[" * 100 + "]" * 100),
        (101, {"spans_decoded": 1, "content_not_json": 1}, 202, '"' + "[" * 101 + "]" * 101 + '"'),
        (500, {"spans_decoded": 1, "content_not_json": 1}, 1000, '"' + "[" * 500 + "]" * 500 + '"'),
        (
            10**5,
            {"spans_decoded": 1, "content_not_json": 1},
            2 * 10**5,
            '"' + "[" * 10**5 + "]" * 10**5 + '"',
        ),
    ],
)
def test_content_nested_deeper_than_100_lands_as_the_raw_string(
    depth, counts, content_bytes, content_json
):
    attr = "[" * depth + "]" * depth
    body = request(
        (
            "assistant",
            [span(TRACE_A, ROOT_A, "t", H05, H05 + S, {"gen_ai.tool.call.arguments": attr})],
        )
    )
    d = otlp.decode(body, 3, PATS)
    assert d.counts == counts
    assert d.spans[0].content_bytes == content_bytes
    assert d.payloads[0].content_json == content_json
