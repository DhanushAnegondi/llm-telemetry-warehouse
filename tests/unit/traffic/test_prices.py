import csv
from pathlib import Path

import pytest
from scripts.load_prices import load_sql

SEED = Path(__file__).parents[3] / "sql" / "seed" / "prices.csv"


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


def test_two_seed_rows_for_one_price_version_are_refused():
    header, first = SEED.read_text().splitlines()[:2]
    with pytest.raises(ValueError, match="twice"):
        load_sql(f"{header}\n{first}\n{first}\n")
