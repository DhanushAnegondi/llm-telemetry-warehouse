set -u
here=$(pwd)
scratch=$(mktemp -d)
while IFS='|' read -r file expr; do
  name=${file%%.*}
  rm -rf "$scratch/checks" && cp -r dq/checks "$scratch/checks"
  sed -i "$expr" "$scratch/checks/$file"
  if cmp -s "dq/checks/$file" "$scratch/checks/$file"; then echo "$name NOT MUTATED"; continue; fi
  LTW_TEST_CHECKS_DIR="$scratch/checks" uv run pytest tests/integration/test_dq_checks.py -q --no-header -k "$name" -p no:cacheprovider > "$scratch/out.txt" 2>&1
  code=$?
  echo "$name mutation=[$expr] exit=$code $(tail -1 "$scratch/out.txt")"
done <<'LIST'
trace_vs_gold.error.py|s/if cost != gold\[0\]:/if False:/
hourly_vs_daily.error.sql|s/is distinct from/is not distinct from/
daily_stale.warn.sql|s/manifest_last_file_id > daily_max_file_id/manifest_last_file_id < daily_max_file_id/
price_scd2.error.sql|s/where previous_to < valid_from/where previous_to > valid_from/
drill_priced.error.sql|s/where t.drill_priced/where not t.drill_priced/
unpriced_calls.error.sql|s/unpriced_calls > 0/unpriced_calls > 1/
orphan_rate.warn.sql|s/rate > 0.001/rate > 0.002/
invoice_month.error.py|s/Decimal("0.02")/Decimal("0.05")/
assistant_usage.error.py|s/Decimal("0.02")/Decimal("0.5")/
payload_leak.error.py|s/pattern.search(text)/pattern.search("")/
eval_version_immutable.error.py|s/if actual != stored:/if False:/
bad_usage.warn.py|s/counts\[2\] + counts\[3\] > counts\[0\]/counts[2] + counts[3] >= counts[0]/
LIST
