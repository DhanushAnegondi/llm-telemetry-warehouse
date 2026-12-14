#!/usr/bin/env bash
set -u
cd "$(dirname "$0")/../../.."
f=src/telemetry/monitor.py
cp $f /tmp/monitor.orig; rm -rf /tmp/monsql; cp -r sql/monitor /tmp/monsql
run() {
  uv run pytest tests/unit/telemetry/test_monitor.py tests/integration/test_monitor.py -q -x 2>&1 | grep -E "^(FAILED|[0-9]+ (passed|failed))" | head -2 | tr '\n' ' '
  echo
  cp /tmp/monitor.orig $f; cp /tmp/monsql/*.sql sql/monitor/
}
m() { echo "MUTANT: $1"; python3 - "$2" "$3" <<'PY'
import sys
p = "src/telemetry/monitor.py"
s = open(p).read()
assert sys.argv[1] in s, "mutation target missing"
open(p, "w").write(s.replace(sys.argv[1], sys.argv[2], 1))
PY
run; }
q() { echo "MUTANT: $1 ($2)"; sed -i "$3" "sql/monitor/$2"; run; }
m "orphan page threshold 1.0 -> 10.0" "ORPHAN_PAGE_PCT = 1.0" "ORPHAN_PAGE_PCT = 10.0"
m "orphan warn threshold 0.1 -> 1.0" "ORPHAN_WARN_PCT = 0.1" "ORPHAN_WARN_PCT = 1.0"
m "unroutable reset not clamped" "max(0, now_b.unroutable - prev.unroutable)" "now_b.unroutable - prev.unroutable"
m "no-baseline marker ignored" 'elif any(marker in r.message for marker in NO_BASELINE):' 'elif False:'
m "resolve own key too" "if s != firing]" "if s is not None]"
m "unreachable broker not handled" "if now_b is None:" "if False:"
m "webhook posted inside the transaction" "if sink.alert(conn, a)]" "if sink.alert(conn, a, webhook_url)]"
m "lag severity page -> warn" 'yield Finding(lag(STREAM, backlog, age_s, LAG_MAX_S), "page", "lander")' 'yield Finding(lag(STREAM, backlog, age_s, LAG_MAX_S), "warn", "lander")'
m "payload age in hours" "/ 86400" "/ 3600"
m "day back in the cost subject" "vs_baseline(check_id, key, value" 'vs_baseline(check_id, f"{key}@{day}", value'
m "open alerts of vanished findings kept" "resolved + sorted(set(open_keys) - current)" "resolved"
m "output p95 limit 50 -> 100" "OUTPUT_P95_MAX_INCREASE_PCT = 50.0" "OUTPUT_P95_MAX_INCREASE_PCT = 100.0"
m "modeler stall is quiet" "if p95_s is None:" "if p95_s is None and False:"
m "pii_leak_hits reads nothing" 'int(inputs.counters.get("lander_pii_hits", 0))' "0"
m "orphan check id not renamed" 'check_id="orphan_span_rate"' 'check_id="orphan_rate"'
m "judge band ignores history" "band(key, passes, total, history)" "band(key, passes, total, [])"
q "counters read own metric rows" counters.sql "s/ and labels->>'subject' is null//"
q "close lag uses end_at for replay" close_lag.sql "s/t.source = 'traffic'/t.source = 'nope'/"
q "output baseline window 7 -> 3 days" output_p95.sql "s/t.day >= l.day - 7/t.day >= l.day - 3/"
q "output baseline includes the current day" output_p95.sql "s/t.day < l.day)/t.day <= l.day)/"
q "open alerts include closed ones" open_alerts.sql "s/ and position('#closed-' in dedup_key) = 0//"
