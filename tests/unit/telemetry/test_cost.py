from datetime import UTC, datetime
from decimal import Decimal

import pytest

from telemetry.cost import Price, Usage, bad_usage, call_cost, out_of_range, pick_price


def ns(text: str) -> int:
    return int(datetime.fromisoformat(text).replace(tzinfo=UTC).timestamp()) * 10**9


HAIKU = Price(
    1,
    "anthropic",
    "claude-haiku-5-5",
    0,
    ns("2026-12-14"),
    None,
    Decimal("0.100000"),
    Decimal("0.500000"),
    Decimal("0.010000"),
    Decimal("0.125000"),
)
HAIKU_LONG = Price(
    2,
    "anthropic",
    "claude-haiku-5-5",
    100001,
    ns("2026-12-14"),
    None,
    Decimal("0.500000"),
    Decimal("2.500000"),
    Decimal("0.050000"),
    Decimal("0.625000"),
)
GPT35 = Price(
    3,
    "openai",
    "gpt-3.5-turbo-0125",
    0,
    ns("2024-01-25"),
    None,
    Decimal("0.500000"),
    Decimal("1.500000"),
    None,
    None,
)
GPT4_BEFORE_DRILL = Price(
    4,
    "openai",
    "gpt-4-1106-preview",
    0,
    ns("2023-11-06"),
    ns("2024-02-15"),
    Decimal("10.000000"),
    Decimal("30.000000"),
    None,
    None,
)
GPT4_DRILL = Price(
    9,
    "openai",
    "gpt-4-1106-preview",
    0,
    ns("2024-02-15"),
    None,
    Decimal("9.000000"),
    Decimal("27.000000"),
    None,
    None,
    drill=True,
)
GPT4_DEFAULT = Price(
    4,
    "openai",
    "gpt-4-1106-preview",
    0,
    ns("2023-11-06"),
    None,
    Decimal("10.000000"),
    Decimal("30.000000"),
    None,
    None,
)


def test_cache_read_and_cache_write_take_their_own_rates():
    assert call_cost(Usage(1000, 200, cache_read=600), HAIKU) == Decimal("0.000146")
    assert call_cost(Usage(500, 100, cache_write=100), HAIKU) == Decimal("0.0001025")


def test_zero_token_term_with_null_rate_costs_nothing():
    assert call_cost(Usage(105, 46), GPT35) == Decimal("0.0001215")


def test_tokens_at_a_null_rate_are_unpriced():
    assert call_cost(Usage(105, 46, cache_read=5), GPT35) is None


def test_call_time_picks_the_price_across_a_drill_row():
    late, midnight = ns("2024-02-14T23:59:59"), ns("2024-02-15T00:00:00")
    drill_prices = [GPT4_BEFORE_DRILL, GPT4_DRILL]
    before = pick_price(drill_prices, "openai", "gpt-4-1106-preview", late, 1000)
    after = pick_price(drill_prices, "openai", "gpt-4-1106-preview", midnight, 1000)
    assert (before, after) == (GPT4_BEFORE_DRILL, GPT4_DRILL)
    assert call_cost(Usage(1000, 100), before) == Decimal("0.013")
    assert call_cost(Usage(1000, 100), after) == Decimal("0.0117")
    default = pick_price([GPT4_DEFAULT], "openai", "gpt-4-1106-preview", midnight, 1000)
    assert default == GPT4_DEFAULT


def test_prompt_tokens_pick_the_tier():
    at = ns("2026-12-15T10:00:00")
    prices = [HAIKU, HAIKU_LONG]
    assert pick_price(prices, "anthropic", "claude-haiku-5-5", at, 100000) == HAIKU
    assert pick_price(prices, "anthropic", "claude-haiku-5-5", at, 100001) == HAIKU_LONG


def test_call_before_the_first_version_or_unknown_model_is_unpriced():
    assert pick_price([HAIKU], "anthropic", "claude-haiku-5-5", ns("2026-12-13"), 10) is None
    assert pick_price([GPT35], "openai", "gpt-3.5-turbo-0613", ns("2024-02-17"), 10) is None


def test_cache_tokens_above_input_or_a_negative_count_is_unpriced():
    assert call_cost(Usage(100, 10, 80, 40), HAIKU) is None
    for bad in (Usage(-1, 10), Usage(100, -1), Usage(100, 10, -1, 0), Usage(100, 10, 0, -1)):
        assert call_cost(bad, HAIKU) is None
    assert call_cost(Usage(100, 10, 60, 40), HAIKU) == Decimal("0.0000106")


INT4_MAX = 2**31 - 1


@pytest.mark.parametrize(
    "usage",
    [
        Usage(INT4_MAX + 1, 0),
        Usage(10, INT4_MAX + 1),
        Usage(INT4_MAX + 1, 5, cache_read=INT4_MAX + 1),
        Usage(INT4_MAX + 1, 5, cache_write=INT4_MAX + 1),
    ],
)
def test_a_count_above_the_int4_range_is_bad_usage_and_unpriced(usage):
    assert bad_usage(usage)
    assert call_cost(usage, HAIKU) is None


def test_a_count_at_the_int4_maximum_is_still_priced():
    assert not bad_usage(Usage(INT4_MAX, INT4_MAX))
    assert call_cost(Usage(INT4_MAX, 0), HAIKU) == Decimal(INT4_MAX) * Decimal("0.1") / 10**6


def test_a_count_below_the_int4_range_is_out_of_range():
    assert out_of_range(Usage(10, -(2**31) - 1))
    assert not out_of_range(Usage(10, -(2**31)))
