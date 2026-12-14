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
hourly_equals_traces.error.sql|s/is distinct from/is not distinct from/
event_time_range.error.sql|s/f.event_hour < timestamptz/f.event_hour <= timestamptz/
judge_fingerprint.error.sql|s/and not exists (/and exists (/
mixed_model_traces.warn.sql|s/t.model = 'mixed'/t.model = 'unknown'/
trace_too_long.warn.sql|s/> interval '1 hour'/>= interval '1 hour'/
landing_orphans.warn.py|s/sorted(listed - on_disk)/sorted(listed \& on_disk)/
hourly_vs_daily.error.sql|s/on s.source = hd.source/on s.source = hd.source and false/
daily_stale.warn.sql|s/on s.source = hd.source/on s.source = hd.source and false/
bad_usage.warn.py|s/if not (Path(root) \/ path).is_file():/if False:/
trace_vs_gold.error.py|s/if unpriced_gold\[trace_id\] > unpriced:/if False:/
LIST
