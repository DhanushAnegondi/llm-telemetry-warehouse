# Runbook

## Reset the dev pipeline

Dev stack only. Use it before a rehearsal or a measured run so the stream, the lake and the marts
hold one run and nothing else. It deletes every span in the stream: nothing upstream keeps a copy,
so the replay must be rerun afterwards. Never run it against a stack you cannot replay. Never
`docker compose down -v` (it also drops `ref.*`, `eval.*` and `schema_migrations`), and never
touch `dcg-*` containers.

Kept: `ref.*`, `eval.*` (written by eval runs), `public.schema_migrations`. Emptied: the stream
`otlp_spans`, `data/lake`, `data/payloads`, `ops.*` data tables and `mart.*`.

Run from the repository root. `docker exec ltw-postgres sh -c 'psql -U "$POSTGRES_USER" -d
"$POSTGRES_DB" ...'` is written `PSQL ...` below; there is no psql on the host.

1. Record the state before: stream length
   (`docker exec ltw-rabbitmq rabbitmqctl -q list_queues name messages`), `ops.stream_commit`
   sums, `ops.landing_file` by kind and source, `mart.trace` by source and model,
   `mart.cost_hourly` and `mart.cost_daily` totals.
2. Keep an evidence copy (outside the repo, it holds trace ids):
   `docker exec ltw-postgres sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --data-only
   -n ops -n mart'` to a file, and `tar -C data -czf <copy>/lake.tgz lake`. Payload files are
   restricted content: list their names and sizes, do not copy them.
3. Stop the consumers by name; a bare `--profile pipeline stop` also stops Postgres, RabbitMQ and
   the Collector: `docker compose --profile pipeline stop lander modeler monitor`. Lander and
   modeler exit 137 (killed after the 10 s grace period); both are crash-safe by design.
4. Make sure no producer is sending: no replay, no live agent, no spike script and no integration
   test against the dev broker (`tests/integration/test_lander.py` publishes to `otlp_spans` on
   the running broker).
5. Delete and declare the stream:
   `docker exec ltw-rabbitmq rabbitmqctl -q delete_queue otlp_spans`, then
   `docker compose up --no-deps streams` (one-shot, prints `declared otlp_spans ...`, exits 0).
   Check: `list_queues name messages type arguments` shows `otlp_spans 0 stream` with
   `x-max-age 7D`.
6. Empty the lake and the payload store, contents only:
   `find data/lake data/payloads -mindepth 1 -delete` (both directories stay, owned by the host
   user).
7. Truncate in one statement:
   `PSQL -v ON_ERROR_STOP=1 -c "truncate ops.landing_file, ops.stream_commit, ops.job_watermark,
   ops.metric, ops.alert, ops.dq_result, mart.trace, mart.cost_hourly, mart.cost_daily"`.
   Check: each of those tables counts 0; `ref.price`, `eval.*` and `schema_migrations` keep their
   counts.
8. Start: `make run` (builds `ltw-app:dev`, starts lander and modeler). The monitor runs apart:
   `docker compose --profile pipeline up -d monitor`, or one pass with
   `docker compose --profile pipeline run --rm --no-deps monitor`
   `python -m telemetry monitor --once`.
9. Replay the day: `make replay DAY=YYYY-MM-DD` (prints `turns_sent spans_dropped
   export_failures`). The day is closed when `ops.landing_file` holds the `ltw.end_of_run` file
   (`eor_ns is not null`), `mart.trace` counts `turns_sent` and the modeler logs `still_open=0`.
   Then `PG_DSN=postgresql://ltw_app:<app password>@127.0.0.1:55432/ltw make daily
   DAY=YYYY-MM-DD SOURCE=traffic`.
10. Record the state after with the same queries as step 1 and check: one source per replay,
    `spans_decoded = spans_landed + spans_dup + spans_invalid`, `n_dlq` 0, `mart.cost_daily`
    equal to the sum of `mart.cost_hourly` per group, `make dq` with `PG_DSN`, `LTW_LAKE`,
    `LTW_PAYLOADS` and `LTW_DATA` set.

Recovery: the evidence copy restores `ops` and `mart` (`psql -f` on the dump after step 7) and the
lake (`tar -xzf`); the stream cannot be restored, so a failed rerun is fixed by replaying again.
