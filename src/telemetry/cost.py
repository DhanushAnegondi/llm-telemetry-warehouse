from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

MTOK = Decimal(1_000_000)
INT4_MAX = 2**31 - 1


@dataclass(frozen=True)
class Usage:
    input: int
    output: int
    cache_read: int = 0
    cache_write: int = 0


@dataclass(frozen=True)
class Price:
    price_id: int
    provider: str
    model: str
    min_prompt_tokens: int
    valid_from_ns: int
    valid_to_ns: int | None
    input: Decimal
    output: Decimal
    cache_read: Decimal | None
    cache_write: Decimal | None
    drill: bool = False


def pick_price(
    prices: Sequence[Price], provider: str, model: str, at_ns: int, prompt_tokens: int
) -> Price | None:
    fits = [
        p
        for p in prices
        if p.provider == provider
        and p.model == model
        and p.valid_from_ns <= at_ns
        and (p.valid_to_ns is None or at_ns < p.valid_to_ns)
        and p.min_prompt_tokens <= prompt_tokens
    ]
    return max(fits, key=lambda p: p.min_prompt_tokens, default=None)


def out_of_range(u: Usage) -> bool:
    return any(
        not -INT4_MAX - 1 <= n <= INT4_MAX for n in (u.input, u.output, u.cache_read, u.cache_write)
    )


def bad_usage(u: Usage) -> bool:
    return (
        min(u.input, u.output, u.cache_read, u.cache_write) < 0
        or u.cache_read + u.cache_write > u.input
        or out_of_range(u)
    )


def call_cost(usage: Usage, price: Price) -> Decimal | None:
    if bad_usage(usage):
        return None
    terms = [
        (usage.input - usage.cache_read - usage.cache_write, price.input),
        (usage.cache_read, price.cache_read),
        (usage.cache_write, price.cache_write),
        (usage.output, price.output),
    ]
    if any(tokens and rate is None for tokens, rate in terms):
        return None
    return sum((tokens * rate for tokens, rate in terms if tokens), Decimal(0)) / MTOK
