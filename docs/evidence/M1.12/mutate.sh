#!/usr/bin/env bash
set -u
cd "$(dirname "$0")/../../.."
f=src/telemetry/monitor.py
q=sql/monitor/counters.sql
c=sql/monitor/close_lag.sql
cp $f /tmp/monitor.orig; cp $q /tmp/counters.orig; cp $c /tmp/close_lag.orig
run() {
  uv run pytest tests/unit/telemetry/test_monitor.py tests/integration/test_monitor.py -q -x 2>&1 | grep -E "^(FAILED|[0-9]+ (passed|failed))" | head -2 | tr '\n' ' '
  echo
  cp /tmp/monitor.orig $f; cp /tmp/counters.orig $q; cp /tmp/close_lag.orig $c
}
m() { echo "MUTANT: $1"; python3 - "$2" "$3" <<'PY'
import sys
p = "src/telemetry/monitor.py"
s = open(p).read()
assert sys.argv[1] in s, "mutation target missing"
open(p, "w").write(s.replace(sys.argv[1], sys.argv[2], 1))
PY
run; }
m "orphan page threshold 1.0 -> 10.0" "ORPHAN_PAGE_PCT = 1.0" "ORPHAN_PAGE_PCT = 10.0"
m "orphan warn threshold 0.1 -> 1.0" "ORPHAN_WARN_PCT = 0.1" "ORPHAN_WARN_PCT = 1.0"
m "silent needs strictly smaller tail" "now_b.tail <= prev.tail" "now_b.tail < prev.tail"
m "unroutable reset not clamped" "max(0, now_b.unroutable - prev.unroutable)" "now_b.unroutable - prev.unroutable"
m "no-baseline marker ignored" 'elif any(marker in r.message for marker in NO_BASELINE):' 'elif False:'
m "resolve own key too" "if s != firing]" "if s is not None]"
m "unreachable broker not handled" "if now_b is None:" "if False:"
m "apply returns the plan, not inserts" "return [a for a in alerts if alert(conn, a, webhook_url)]" "[alert(conn, a, webhook_url) for a in alerts]; return alerts"
m "lag subject-less (page severity -> warn)" 'yield Finding(lag(STREAM, backlog, age_s, LAG_MAX_S), "page", "lander")' 'yield Finding(lag(STREAM, backlog, age_s, LAG_MAX_S), "warn", "lander")'
m "payload age in hours" "/ 86400" "/ 3600"
echo "MUTANT: counters read the monitor's own metric rows"
sed -i "s/ and labels->>'subject' is null//" $q; run
echo "MUTANT: close lag uses end_at for replay"
sed -i "s/t.source = 'traffic'/t.source = 'nope'/" $c; run
