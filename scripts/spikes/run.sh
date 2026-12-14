set -uo pipefail
id=$1
shift
out=${EVIDENCE_FILE:-docs/evidence/M1.1/$id.txt}
[ -n "${APPEND:-}" ] || : > "$out"
{
  echo "spike: $id"
  echo "command: $*"
  echo "start: $(date -u +%FT%TZ)"
  "$@"
  rc=$?
  echo "end: $(date -u +%FT%TZ)"
  echo "exit: $rc"
} >> "$out" 2>&1
tail -n 18 "$out"
exit $rc
