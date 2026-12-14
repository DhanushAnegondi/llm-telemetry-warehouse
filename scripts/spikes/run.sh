set -uo pipefail
id=$1
shift
out=docs/evidence/M1.1/$id.txt
{
  echo "spike: $id"
  echo "command: $*"
  echo "start: $(date -u +%FT%TZ)"
  "$@"
  rc=$?
  echo "end: $(date -u +%FT%TZ)"
  echo "exit: $rc"
} > "$out" 2>&1
cat "$out"
exit $rc
