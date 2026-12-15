import csv
import os
import subprocess
import sys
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
RATES = [
    "input_per_mtok",
    "output_per_mtok",
    "cache_read_per_mtok",
    "cache_write_per_mtok",
    "batch_factor",
]

LOAD = """create temp table seed as select $columns from ref.price with no data;
copy seed ($columns) from stdin with (format csv);
$rows\\.
insert into ref.price ($columns) select $columns from seed s
where not exists (
  select 1 from ref.price p
  where $same_version and $same_rates
    and p.price_id = (select max(l.price_id) from ref.price l where $latest_version)
);
"""


def same(left: str, right: str, columns: list[str]) -> str:
    return " and ".join(f"{left}.{c} is not distinct from {right}.{c}" for c in columns)


def load_sql(text: str) -> str:
    out = StringIO()
    writer = csv.writer(out, lineterminator="\n")
    seen = set()
    for r in csv.DictReader(StringIO(text, newline="")):
        key = tuple(r[c] for c in KEY)
        if key in seen:
            raise ValueError(f"price version {key} is in the seed twice")
        seen.add(key)
        writer.writerow([r[c] for c in COLUMNS])
    return Template(LOAD).substitute(
        columns=", ".join(COLUMNS),
        rows=out.getvalue(),
        same_version=same("p", "s", KEY),
        same_rates=same("p", "s", RATES),
        latest_version=same("l", "s", KEY),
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
