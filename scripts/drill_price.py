import sys
from datetime import date
from decimal import Decimal

from scripts.load_prices import load_sql, run

DRILL_IN, DRILL_OUT = Decimal(9), Decimal(30)
DRILL_FROM = date(2024, 2, 15)
DRILL_CSV = (
    "provider,model,min_prompt_tokens,valid_from,input_per_mtok,output_per_mtok,"
    "cache_read_per_mtok,cache_write_per_mtok,batch_factor,drill,source_card,source_url,"
    "observed_on\n"
    f"openai,gpt-4-1106-preview,0,{DRILL_FROM}T00:00:00Z,{DRILL_IN:.6f},{DRILL_OUT:.6f},,,,true,"
    "drill,docs/design.md section 9,2026-12-14\n"
)


if __name__ == "__main__":
    sys.exit(run(load_sql(DRILL_CSV)))
