set -euo pipefail
shopt -s nullglob
export LC_ALL=C
dir=${MIGRATIONS_DIR:-sql/migrations}
db=${MIGRATE_DB:-ltw}
pg() { docker exec -i ltw-postgres psql -X -q -v ON_ERROR_STOP=1 -U "${POSTGRES_USER:-ltw_admin}" -d "$db" "$@"; }
pg -c "create table if not exists public.schema_migrations (name text primary key, sha256 text not null, applied_at timestamptz not null default now())"
applied=0
for f in "$dir"/*.sql; do
  name=$(basename "$f")
  [[ $name =~ ^[A-Za-z0-9_.-]+$ ]] || { echo "bad migration name: $name" >&2; exit 2; }
  sum=$(sha256sum "$f" | cut -d' ' -f1)
  have=$(pg -tA -c "select sha256 from public.schema_migrations where name = '$name'")
  if [ -n "$have" ]; then
    [ "$have" = "$sum" ] || { echo "migration $name changed after it was applied" >&2; exit 4; }
    continue
  fi
  { cat "$f"; printf "\ninsert into public.schema_migrations (name, sha256) values ('%s', '%s');\n" "$name" "$sum"; } | pg -1 -f -
  applied=$((applied + 1))
done
echo "applied $applied"
