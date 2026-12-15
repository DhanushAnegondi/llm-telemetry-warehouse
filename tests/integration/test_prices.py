import csv
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import psycopg
import pytest
from scripts.drill_price import DRILL_CSV
from scripts.load_prices import COLUMNS, load_sql, run

pytestmark = pytest.mark.integration

ROOT = Path(__file__).parents[2]
MIGRATION = ROOT / "sql" / "migrations" / "0003_ref.sql"
SEED = ROOT / "sql" / "seed" / "prices.csv"
GPT4 = "gpt-4-1106-preview"
HAIKU = "claude-haiku-5-5"

TIER = """
select input_per_mtok, output_per_mtok from ref.model_prices(%(drill)s) p
where provider = %(provider)s and model = %(model)s and valid @> %(at)s::timestamptz
  and min_prompt_tokens = (
    select max(min_prompt_tokens) from ref.model_prices(%(drill)s)
    where provider = p.provider and model = p.model and valid @> %(at)s::timestamptz
      and min_prompt_tokens <= %(tokens)s)
"""


def utc(*ymdhms: int) -> datetime:
    return datetime(*ymdhms, tzinfo=UTC)


def insert_rows(conn: psycopg.Connection, text: str) -> None:
    columns = ", ".join(COLUMNS)
    marks = ", ".join(f"%({c})s" for c in COLUMNS)
    for row in csv.DictReader(text.splitlines(keepends=True)):
        values = {c: row[c] or None for c in COLUMNS}
        conn.execute(f"insert into ref.price ({columns}) values ({marks})", values)  # noqa: S608


@pytest.fixture
def prices(pg: psycopg.Connection) -> psycopg.Connection:
    pg.execute(MIGRATION.read_text())
    insert_rows(pg, SEED.read_text(encoding="utf-8"))
    insert_rows(pg, DRILL_CSV)
    return pg


def price_at(conn, model, at, *, drill=False, tokens=0, provider="openai"):
    params = {"provider": provider, "model": model, "at": at, "tokens": tokens, "drill": drill}
    row = conn.execute(TIER, params).fetchone()
    return None if row is None else tuple(Decimal(v) for v in row)


def test_drill_row_applies_from_the_15th_and_only_when_asked(prices):
    before, on = utc(2024, 2, 14, 23, 59, 59), utc(2024, 2, 15)
    assert price_at(prices, GPT4, before, drill=True) == (10, 30)
    assert price_at(prices, GPT4, on, drill=True) == (9, 30)
    assert price_at(prices, GPT4, utc(2024, 2, 20), drill=False) == (10, 30)


def test_no_price_before_the_first_valid_from(prices):
    model = "gpt-3.5-turbo-0125"
    assert price_at(prices, model, utc(2024, 1, 24)) is None
    assert price_at(prices, model, utc(2024, 1, 25)) == (Decimal("0.5"), Decimal("1.5"))


def test_haiku_tier_is_chosen_by_prompt_length(prices):
    now = utc(2026, 12, 15)
    args = {"provider": "anthropic"}
    assert price_at(prices, HAIKU, now, tokens=100_000, **args) == (Decimal("0.1"), Decimal("0.5"))
    assert price_at(prices, HAIKU, now, tokens=100_001, **args) == (Decimal("0.5"), Decimal("2.5"))


def test_drill_row_is_flagged_and_hidden_unless_asked(prices):
    drill_ids = {r[0] for r in prices.execute("select price_id from ref.price where drill")}
    shown = {r[0] for r in prices.execute("select price_id from ref.model_prices(false)")}
    all_ids = {r[0] for r in prices.execute("select price_id from ref.model_prices(true)")}
    assert len(drill_ids) == 1
    assert not drill_ids & shown
    assert drill_ids <= all_ids


HEADER = ",".join(COLUMNS) + "\n"


def seed_csv(output: str, drill: str = "false") -> str:
    row = f"openai,{GPT4},0,2024-01-01T00:00:00Z,10,{output},,,,{drill},card,https://x,2026-12-15\n"
    return HEADER + row


@pytest.fixture
def loader(pg, scratch_dsn, monkeypatch):
    monkeypatch.setenv("LTW_DB", psycopg.conninfo.conninfo_to_dict(scratch_dsn)["dbname"])
    pg.execute(MIGRATION.read_text())

    def load(text: str) -> list[tuple]:
        assert run(load_sql(text)) == 0
        return pg.execute(
            "select price_id, input_per_mtok, output_per_mtok from ref.price order by price_id"
        ).fetchall()

    return load


def test_a_corrected_rate_for_the_same_version_is_appended_and_wins(loader, pg):
    assert loader(seed_csv("30")) == [(1, 10, 30)]
    assert loader(seed_csv("36")) == [(1, 10, 30), (2, 10, 36)]
    assert price_at(pg, GPT4, utc(2024, 2, 1)) == (10, 36)


def test_an_identical_reload_inserts_nothing(loader):
    loader(seed_csv("30"))
    loader(seed_csv("36"))
    assert len(loader(seed_csv("36"))) == 2


def test_reverting_to_an_older_rate_is_a_new_row_not_a_skip(loader, pg):
    loader(seed_csv("30"))
    loader(seed_csv("36"))
    assert len(loader(seed_csv("30"))) == 3
    assert price_at(pg, GPT4, utc(2024, 2, 1)) == (10, 30)


def test_a_drill_row_is_a_separate_version_from_the_same_rates(loader):
    loader(seed_csv("30"))
    assert len(loader(seed_csv("30", drill="true"))) == 2
