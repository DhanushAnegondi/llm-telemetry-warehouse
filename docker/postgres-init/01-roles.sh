set -e
psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" <<SQL
create role ltw_app login password '$LTW_APP_PASSWORD';
create role ltw_reader login password '$LTW_READER_PASSWORD';
create role ltw_payload login password '$LTW_PAYLOAD_PASSWORD';
SQL
