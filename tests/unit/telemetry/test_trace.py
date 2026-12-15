from datetime import UTC, datetime
from decimal import Decimal

from telemetry.cost import Price
from telemetry.trace import SpanRow, build

T0 = 1_797_000_000 * 10**9
TID = bytes.fromhex("0af7651916cd43dd8448eb211c80319c")
HAIKU = Price(
    1,
    "anthropic",
    "claude-haiku-5-5",
    0,
    T0 - 10**12,
    None,
    Decimal("0.100000"),
    Decimal("0.500000"),
    Decimal("0.010000"),
    Decimal("0.125000"),
)
APP = dict(feature="ltw-assistant-demo", tenant="local", prompt_version="v1")


def span(sid: int, parent: int | None, name: str, start_s: float, **kw) -> SpanRow:
    return SpanRow(
        trace_id=TID,
        span_id=sid.to_bytes(8, "big"),
        parent_span_id=None if parent is None else parent.to_bytes(8, "big"),
        name=name,
        start_ns=T0 + int(start_s * 10**9),
        end_ns=T0 + int((start_s + 1) * 10**9),
        source="assistant",
        **kw,
    )


def chat(sid: int, parent: int | None, start_s: float, inp: int, out: int, **kw) -> SpanRow:
    return span(
        sid,
        parent,
        "chat claude-haiku-5-5",
        start_s,
        operation="chat",
        provider="anthropic",
        response_model="claude-haiku-5-5",
        input_tokens=inp,
        output_tokens=out,
        usage_source="provider",
        **APP,
        **kw,
    )


def subset(row: dict, want: dict) -> dict:
    return {k: row.get(k) for k in want}


def test_agent_trace_costs_leaf_model_calls_only():
    spans = [
        span(
            1,
            None,
            "invoke_agent ltw-assistant",
            0,
            operation="invoke_agent",
            provider="anthropic",
            response_model="claude-haiku-5-5",
            input_tokens=1500,
            output_tokens=300,
            cache_read_tokens=600,
            cache_write_tokens=100,
            **APP,
        ),
        chat(2, 1, 1, 1000, 200, cache_read_tokens=600),
        span(3, 1, "execute_tool get_weather", 2, operation="execute_tool"),
        chat(4, 1, 3, 500, 100, cache_write_tokens=100),
    ]
    want = dict(
        root_name="invoke_agent ltw-assistant",
        feature="ltw-assistant-demo",
        tenant="local",
        provider="anthropic",
        model="claude-haiku-5-5",
        n_spans=4,
        n_calls=2,
        n_tools=1,
        n_errors=0,
        orphan_spans=0,
        depth=2,
        input_tokens=1500,
        output_tokens=300,
        cache_read_tokens=600,
        cache_write_tokens=100,
        max_call_output_tokens=200,
        cost_usd=Decimal("0.0002485"),
        unpriced_calls=0,
        usage_source="provider",
        start_at=datetime.fromtimestamp(T0 // 10**9, UTC),
    )
    assert subset(build(spans, [HAIKU]).row, want) == want


def test_inference_wrapping_inference_prices_the_inner_call_only():
    spans = [
        span(1, None, "invoke_agent ltw-assistant", 0, **APP),
        chat(2, 1, 1, 1000, 200),
        chat(3, 2, 1.5, 1000, 200),
    ]
    want = dict(n_calls=1, input_tokens=1000, cost_usd=Decimal("0.0002"), depth=3)
    assert subset(build(spans, [HAIKU]).row, want) == want


def test_tool_only_trace_gets_sentinels_and_no_calls():
    spans = [span(7, None, "execute_tool get_weather", 0, operation="execute_tool")]
    want = dict(
        root_name="execute_tool get_weather",
        feature="unknown",
        tenant="unknown",
        prompt_version="unknown",
        provider="unknown",
        model="unknown",
        usage_source="none",
        turn_index=None,
        toxic=None,
        n_spans=1,
        n_calls=0,
        n_tools=1,
        orphan_spans=1,
        cost_usd=Decimal(0),
        unpriced_calls=0,
        input_tokens=0,
    )
    assert subset(build(spans, [HAIKU]).row, want) == want


def test_duplicate_span_keeps_the_lowest_offset_and_counts_the_conflict():
    root = span(1, None, "invoke_agent ltw-assistant", 0, **APP, stream_offset=3, file_id=1)
    first = chat(2, 1, 1, 1000, 200, stream_offset=3, file_id=1)
    again = chat(2, 1, 1, 9999, 200, stream_offset=5, file_id=2)
    result = build([again, root, first], [HAIKU])
    want = dict(n_spans=2, input_tokens=1000, first_file_id=1, last_file_id=1)
    assert (subset(result.row, want), result.span_conflicts) == (want, 1)


def test_call_without_usage_counts_zero_tokens():
    spans = [span(1, None, "invoke_agent ltw-assistant", 0, **APP)]
    spans.append(chat(2, 1, 1, None, None, status_code=2))
    result = build(spans, [HAIKU])
    want = dict(n_calls=1, n_errors=1, input_tokens=0, cost_usd=Decimal(0))
    assert (subset(result.row, want), result.calls_without_usage) == (want, 1)


def test_an_out_of_range_call_is_unpriced_counted_and_keeps_the_row_inside_int4():
    spans = [span(1, None, "invoke_agent ltw-assistant", 0, **APP)]
    spans.append(chat(2, 1, 1, 500, 100))
    spans.append(chat(3, 1, 2, 100, 2**31))
    result = build(spans, [HAIKU])
    want = dict(
        n_calls=2,
        input_tokens=500,
        output_tokens=100,
        max_call_output_tokens=100,
        cost_usd=Decimal("0.0001"),
        unpriced_calls=1,
    )
    assert (subset(result.row, want), result.bad_usage_calls) == (want, 1)


def test_an_out_of_range_call_carries_zero_tokens_into_the_gold_calls_too():
    spans = [span(1, None, "invoke_agent ltw-assistant", 0, **APP)]
    spans.append(chat(2, 1, 1, 500, 100))
    spans.append(chat(3, 1, 2, 100, -(2**31) - 1))
    result = build(spans, [HAIKU])
    assert result.row["max_call_output_tokens"] == 100
    assert sorted((c.usage.input, c.usage.output) for c in result.calls) == [(0, 0), (500, 100)]
