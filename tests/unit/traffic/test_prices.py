import csv
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from scripts.drill_price import DRILL_CSV
from scripts.load_prices import load_rows, load_sql, parse_rows, price_at

SEED = Path(__file__).parents[3] / "sql" / "seed" / "prices.csv"
GPT4 = "gpt-4-1106-preview"


def utc(*ymdhms: int) -> datetime:
    return datetime(*ymdhms, tzinfo=UTC)


def test_drill_row_applies_from_the_15th_and_only_when_asked():
    rows = load_rows(SEED) + parse_rows(DRILL_CSV)
    before, on = utc(2024, 2, 14, 23, 59, 59), utc(2024, 2, 15)
    assert price_at(rows, "openai", GPT4, before, include_drill=True).input == Decimal("10")
    assert price_at(rows, "openai", GPT4, on, include_drill=True).input == Decimal("9")
    assert price_at(rows, "openai", GPT4, utc(2024, 2, 20), include_drill=False).input == 10


def test_no_price_before_the_first_valid_from():
    rows = load_rows(SEED)
    assert price_at(rows, "openai", "gpt-3.5-turbo-0125", utc(2024, 1, 24)) is None
    assert price_at(rows, "openai", "gpt-3.5-turbo-0125", utc(2024, 1, 25)).output == Decimal("1.5")


def test_haiku_tier_is_chosen_by_prompt_length():
    rows = load_rows(SEED)
    now = utc(2026, 12, 15)
    assert price_at(
        rows, "anthropic", "claude-haiku-5-5", now, prompt_tokens=100_000
    ).input == Decimal("0.1")
    assert price_at(
        rows, "anthropic", "claude-haiku-5-5", now, prompt_tokens=100_001
    ).input == Decimal("0.5")


def test_every_row_has_a_source_and_unverified_rows_say_so():
    with SEED.open() as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 6
    assert all(r["source_card"] and r["source_url"] and r["observed_on"] for r in rows)
    assert not [r for r in rows if r["drill"] == "true"]
    assert all("unverified" in r["note"] for r in rows if r["model"] == "gpt-3.5-turbo-0125")


def test_a_reload_on_another_day_is_the_same_price_version():
    sql = load_sql(SEED.read_text())
    assert "observed_on is not distinct" not in sql
    assert "p.valid_from is not distinct from s.valid_from" in sql
    assert "p.drill is not distinct from s.drill" in sql


def test_drill_row_is_the_interfaces_row_and_flagged():
    (drill,) = parse_rows(DRILL_CSV)
    assert (drill.model, drill.valid_from, drill.input, drill.drill) == (
        GPT4,
        utc(2024, 2, 15),
        9,
        True,
    )
    assert drill.output == 30
