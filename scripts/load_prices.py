import csv
import os
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from io import StringIO
from pathlib import Path
from string import Template

SEED = Path(__file__).parents[1] / "sql" / "seed" / "prices.csv"
COLUMNS = [
    "provider",
    "model",
    "min_prompt_tokens",
    "valid_from",
    "input_per_mtok",
    "output_per_mtok",
    "cache_read_per_mtok",
    "cache_write_per_mtok",
    "batch_factor",
    "drill",
    "source_card",
    "source_url",
    "observed_on",
]

KEY = ["provider", "model", "min_prompt_tokens", "valid_from", "drill"]

LOAD = """create temp table seed as select $columns from ref.price with no data;
copy seed ($columns) from stdin with (format csv);
$rows\\.
insert into ref.price ($columns) select $columns from seed s
where not exists (select 1 from ref.price p where $same_version);
"""


@dataclass(frozen=True)
class Price:
    provider: str
    model: str
    min_prompt_tokens: int
    valid_from: datetime
    input: Decimal
    output: Decimal
    drill: bool


def load_rows(path: Path) -> list[Price]:
    return parse_rows(path.read_text(encoding="utf-8"))


def parse_rows(text: str) -> list[Price]:
    return [
        Price(
            provider=r["provider"],
            model=r["model"],
            min_prompt_tokens=int(r["min_prompt_tokens"]),
            valid_from=datetime.fromisoformat(r["valid_from"]),
            input=Decimal(r["input_per_mtok"]),
            output=Decimal(r["output_per_mtok"]),
            drill=r["drill"] == "true",
        )
        for r in csv.DictReader(StringIO(text, newline=""))
    ]


def price_at(
    rows: list[Price],
    provider: str,
    model: str,
    at: datetime,
    include_drill: bool = False,
    prompt_tokens: int = 0,
) -> Price | None:
    live = [
        r
        for r in rows
        if (r.provider, r.model) == (provider, model)
        and r.valid_from <= at
        and (include_drill or not r.drill)
    ]
    tiers = [r.min_prompt_tokens for r in live if r.min_prompt_tokens <= prompt_tokens]
    tier = [r for r in live if r.min_prompt_tokens == max(tiers, default=-1)]
    return max(tier, key=lambda r: r.valid_from, default=None)


def load_sql(text: str) -> str:
    out = StringIO()
    writer = csv.writer(out, lineterminator="\n")
    for r in csv.DictReader(StringIO(text, newline="")):
        writer.writerow([r[c] for c in COLUMNS])
    return Template(LOAD).substitute(
        columns=", ".join(COLUMNS),
        rows=out.getvalue(),
        same_version=" and ".join(f"p.{c} is not distinct from s.{c}" for c in KEY),
    )


def run(sql: str) -> int:
    user = os.environ.get("POSTGRES_USER", "ltw_admin")
    db = os.environ.get("LTW_DB", "ltw")
    cmd = ["docker", "exec", "-i", "ltw-postgres", "psql", "-X", "-1", "-v", "ON_ERROR_STOP=1"]
    return subprocess.run([*cmd, "-U", user, "-d", db, "-f", "-"], input=sql, text=True).returncode


def main() -> int:
    return run(load_sql(SEED.read_text(encoding="utf-8")))


if __name__ == "__main__":
    sys.exit(main())
