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

Month replay: `OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:4318 uv run python -m traffic --month
2024-02 --root data/raw --run <run>`. `--root` is the folder that holds `wildchat/`, as in `make
replay`; with `--root data/raw/wildchat` the replay finds no turns and exits 1 before it sends.

**Lander stopped on a message.** Signs: `stream_lag_s` page that keeps rising, `ltw-lander` exited
or restarting, the same traceback from `otlp.decode` at the same offset in `docker logs
ltw-lander`, `ops.stream_commit` stuck at one `last_offset`. Contain: stop the producers; the
stream keeps the backlog for 7 days (`x-max-age`), so nothing is lost while the lander is down.
Leave the lander stopped. A `DecodeError` prints `lander: page: undecodable message at offset N`;
any other exception (M3.1: `UnicodeEncodeError` on a lone surrogate at offset 589) is a lander
defect: record the offset and the traceback, send it to the lander owner, deploy the fix with
`make run` and the lander resumes at its next offset. Do not use `--skip-offset N` for a message
that holds real spans: it drops every span of that message and the month no longer reconciles.
After the fix, rerun the replay if it printed `export_failures` above 0 (D-018).

## Correct a price

Edit the rate in `sql/seed/prices.csv`, keep `valid_from`, run `make prices`. A changed rate for the
same (provider, model, min_prompt_tokens, valid_from) is appended as a new `ref.price` row and the
newest `price_id` wins (D-009); an identical reload inserts nothing. Old traces keep the old price
until you restate them: run
`python -m telemetry modeler --reprice --from T1 --to T2` (UTC, T1 < T2) over the affected dates,
then `make dq`.

## Drills

One module per row of the failure table (design section 12): `scripts/drills/<name>.py`. Run one
with `make drill NAME=<name> ARGS='...'` or `uv run python -m scripts.drills <name> ...`. Each
prints `PASS` or `FAIL` per check with the wanted and the observed value, a last line
`PASS|FAIL <name>: k/n checks`, and exits 0 or 1. Environment: `PG_DSN` (app role, dev
Postgres) and `LTW_AMQP_URL` for the dev-stack drills; the scratch drills need only the running
stack.

Scratch drills touch nothing of the dev pipeline: each creates the database `ltw_drill_<id>`, the
stream `otlp_spans_<tag>_<pid>` (and for `pii` a Collector container `drill-collector-<pid>` with
the repository config and only the routing key changed), runs the real lander and modeler in
process, then drops all of it. Safe beside a month run. No Claude API call.

| Name | Table row | Kind | Needs | Undo |
|---|---|---|---|---|
| `dup_export` | Duplicate export | scratch | - | none needed |
| `modeler_crash` | Modeler crash mid-upsert | scratch | - | none needed |
| `pii` | PII in prompts | scratch | Docker, `ltw_default` network | none needed |
| `propagation` | Broken context propagation | scratch, fake client | - | none needed |
| `judge_swap` | Judge swapped silently | scratch, fake client | - | none needed |
| `price` | Mid-month price change | dev DB | `PG_DSN`, `LTW_LAKE`, February in `mart.trace` | `--reprice` |
| `late_child` | Late child span | dev stack, own 2-call trace | `--log usage.jsonl`, `--settle` | none |
| `lander_crash` | Lander crash mid-file | dev stack replay | `--day D --clean-cost USD` | restarts `ltw-lander` |
| `pg_down` | Postgres down | dev stack replay | `--day D` (`--hold 120`) | starts `ltw-postgres` |
| `rmq_restart` | RabbitMQ restart | dev stack replay | `--day D` | none |

Replay drills (`lander_crash`, `pg_down`, `rmq_restart`) start `make replay DAY=D`, wait
`--after` seconds (default 20), inject, hold `--hold` seconds, restore, wait for the replay to
print `turns_sent`, then wait up to `--settle` seconds (default 600) for `mart.trace` to count
`turns_sent` and for the lander ledger to reach the stream tail. Counts are scoped to the replay day (`mart.trace` rows of source `traffic` whose `start_at` is
that UTC day) and the day must hold 0 traces before the drill, so run them on a reset stack
(Reset the dev pipeline), one at a time. A replay that ends before `--after` seconds never got the
fault: the drill FAILs `fault_injected`, never passes. `lander_crash` waits up to 90 s after
`--after` for a `.tmp` file in the lake (the lander flushes about every 30 s) and kills then; it also
FAILs `kill_mid_write`
when the kill left no `.tmp` and no unmanifested span file, and checks `landing_orphans` lists
the unmanifested files. `late_child` reads the `late_spans` metric total before it starts and checks the difference.

`price` runs design section 9 steps 1-6 end to end and undoes in a `finally`. It stops `ltw-modeler`
first and starts it again at the end, because the running loop holds the modeler advisory lock for
life and `--reprice` exits 4 beside it. If the process died
between insert and undo, run `make drill NAME=price ARGS=--reprice`: it reprices February with
default prices and checks `drill_priced` is 0. The drill row stays in `ref.price` as audit.

Not covered by a drill run: the `trace_vs_gold` and gold-duplicate leg of `dup_export` (needs
Spark `daily`). `late_child` builds its own 2-call trace with service.name `drill` through the
producer path (a fake client, the real exporter), because real prompts rarely call the tool. It exports
chat 1 and an `ltw.end_of_run` marker, waits for revision 1 in `mart.trace`, then exports chat 2
as a late child and checks revision 2. The lander files service.name `drill` under source
`other` (design section 6), so the hourly check reads `other` and traffic and assistant stay
clean. Its usage log defaults to `data/drills/late_child.jsonl`.
