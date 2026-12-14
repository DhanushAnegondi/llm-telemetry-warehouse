import sys

from scripts.load_prices import load_sql, run

DRILL_CSV = (
    "provider,model,min_prompt_tokens,valid_from,input_per_mtok,output_per_mtok,"
    "cache_read_per_mtok,cache_write_per_mtok,batch_factor,drill,source_card,source_url,"
    "observed_on\n"
    "openai,gpt-4-1106-preview,0,2024-02-15T00:00:00Z,9.000000,30.000000,,,,true,drill,"
    "docs/design.md section 9,2026-12-14\n"
)


if __name__ == "__main__":
    sys.exit(run(load_sql(DRILL_CSV)))
