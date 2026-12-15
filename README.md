# llm-telemetry-warehouse

This project is a telemetry warehouse and eval platform for LLM calls. An application sends
OpenTelemetry GenAI spans. A Collector redacts them and puts them on a RabbitMQ stream. A lander
writes them to a Parquet lake. A modeler builds cost marts in Postgres, and Spark builds a daily
mart. A Claude judge scores the answers. A regression gate uses the judge only for rubric items
that agree with human labels. The traffic is real: one month of WildChat-1M (February 2024)
replayed with its original event time, plus a live Claude agent. The services run in Docker.
The command-line tools run on the same host.

![Animated capture: the Grafana dashboard for 2024-02-20 while make replay DAY=2024-02-20 runs a
second time; the mart numbers do not change](docs/demo/demo.gif)

The GIF shows a replay of a day that the pipeline already holds. The stream grows by 68 messages
and the lander lands 8,419 spans again. The marts stay the same: 4,209 traces and $157.449406500.
Source: [demo-run.txt](docs/demo/demo-run.txt). Date: 2026-12-15, revision `19db8b2`.

## Results

The main run replayed February 2024 at 2000x and added 150 live agent calls on a reset dev stack.
Every row links to the file that holds the commands and the verbatim output.

| Claim | Measured | Evidence |
|---|---|---|
| The replay loses no span | 89,336 turns sent, 0 spans dropped, 0 export failures | [02-replay.txt](docs/evidence/M3.1/02-replay.txt) |
| Every turn becomes one trace | 89,336 traffic and 150 live agent traces; commit gap 0; dead letters 0; PII hits 0 | [04-close-oracle.txt](docs/evidence/M3.1/04-close-oracle.txt) |
| Cost matches an independent invoice recompute | $3,206.6387085 over 89,336 calls; difference 0 for every model | [04-close-oracle.txt](docs/evidence/M3.1/04-close-oracle.txt) |
| The hourly and daily paths agree | 0 of 2,416 groups differ | [05-daily.txt](docs/evidence/M3.1/05-daily.txt) |
| Data quality | 18 of 19 checks pass; `landing_orphans` warns on 52 files left by the crash drills | [06-checks.txt](docs/evidence/M3.1/06-checks.txt), [10-after-drills.txt](docs/evidence/M3.1/10-after-drills.txt) |
| Service levels | 5 of 5 pass: freshness p95 232 s, Grafana panel queries p95 81 ms (SQL only, render time not included), 0 duplicate spans, invoice difference 0% | [09-slo.txt](docs/evidence/M3.1/09-slo.txt) |
| Failure drills | 5 of 5 pass | [07b-drills-fixed.txt](docs/evidence/M3.1/07b-drills-fixed.txt), [07c-rmq-restart.txt](docs/evidence/M3.1/07c-rmq-restart.txt) |
| The judge does not reach the human-agreement target (a miss) | Cohen's kappa 0.306, 0.190 and 0.374 against a target of 0.7 | [calibration.md](docs/evidence/M1.10/calibration.md) |
| The gate is closed by design | No item is gated. A planted bad prompt moves `answers_request` by -0.141. A no-change prompt moves it by 0.000 | [08-gate.txt](docs/evidence/M3.1/08-gate.txt) |
| Live agent cost | $0.0377 for 150 traces | [03-assistant.txt](docs/evidence/M3.1/03-assistant.txt) |
| A fresh gate run is too expensive | $18.62 against a $15 guard (a miss) | [09-slo.txt](docs/evidence/M3.1/09-slo.txt) |

## Architecture

![As-built stack](docs/figures/stack.png)

The services are in [compose.yaml](compose.yaml). The Python code is in `src/`. The figure shows
the span path in blue.

| Component | What it does | Version |
|---|---|---|
| Replayer (`src/traffic`) | Sends WildChat-1M turns as GenAI spans. It keeps the original event time. | Python 3.12 |
| Live agent (`src/assistant`) | Makes real Claude calls and exports a span for each call. | Claude Haiku 5.5 |
| OpenTelemetry Collector | Masks email addresses and phone numbers. Batches up to 128 spans (1 s timeout). Publishes to RabbitMQ. | contrib 0.167.0 |
| RabbitMQ | Keeps the spans on the stream `otlp_spans` for 7 days. | 4.4.1 |
| `lander` | Reads the stream. Writes hourly span Parquet files and a restricted payload store. | Python 3.12 |
| Parquet lake | Holds the span files. It is the source of truth for every mart. | pyarrow 17 or newer |
| `modeler` | Every 30 s, closes finished traces, prices each call, and upserts the marts. | Python 3.12 |
| Postgres | Holds the schemas `mart`, `ops`, `ref` and `eval`. | 17.12 |
| Spark `daily` | Reads one day of span files. Writes the gold `llm_calls` Parquet. | 4.3.0 |
| `evals` | Samples a dataset, runs the judge, calibrates it, and runs the gate. | Claude Sonnet 5.5 |
| `dqkit` and `monitor` | `dqkit` runs the data quality checks on demand (`make dq`). `monitor` checks the pipeline every 60 s and raises alerts. | in `src/` |
| Grafana | Reads the `mart` and `eval` schemas and `ops.alert` as `ltw_reader`. It never writes. | OSS 12.3.1 |

## How a span moves

![A span's journey: event time, hour, watermark, close, price, mart rows](docs/figures/span-journey.png)

The figure uses example values. This section follows one real trace from the dev database. It is
a replayed February turn: trace `848785ec8b685dc708ae8f938148e446`, started at 2024-02-17
03:08:36 UTC. The full output is in [trace-walk.txt](docs/evidence/M4.2/trace-walk.txt). The
queries ran on the live dev Postgres with `docker exec ltw-postgres psql`. In the examples, `PSQL`
stands for `docker exec ltw-postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" ...'`.
Postgres holds no raw span row. The span rows come from the Parquet file that the lander wrote.

**1. The span rows.** Query `ops.landing_file` for `file_id` 1719 to find the file. The file is in
`spans/source=traffic/event_date=2024-02-17/hour=03/` and has the offsets 682 to 708 in its name.
The trace has two spans, both at stream offset 702. These fields come from that file. The prompt
and answer text is never in a span row. When payload sampling keeps a span, the lander writes
its text to the restricted payload store. For this trace `payload_kept` is `False`, so the text
is not stored.

```text
name            chat gpt-3.5-turbo-0613      name            chat_turn
kind            3 (client)                   kind            2 (server)
span_id         214a4d875bb215e7             span_id         e26b4f3ec9ecf2c8
parent_span_id  e26b4f3ec9ecf2c8             parent_span_id  None
start_ns        1708139316000000000          start_ns        1708139316000000000
provider        openai                       feature         wildchat-gpt35
input_tokens    776                          tenant          Hong Kong
output_tokens   569                          prompt_version  wildchat-unknown
usage_source    rebuilt:tiktoken-cl100k_base:cookbook
payload_kept    False                        stream_offset   702
```

The left column is the call span. The right column is its parent, the root span. The root span
has no token counts. The replayer rebuilds the token counts of the call span with `tiktoken`.
`usage_source` records this. The tenant is the country of the WildChat user.

**2. The `mart.trace` row.** The modeler closes the trace when the watermark passes the last end
time plus 3 minutes. The row below is one trace, so one row.

```text
$ PSQL -x -c "select ... from mart.trace where trace_id = decode('8487...e446','hex')"
trace_id       | 848785ec8b685dc708ae8f938148e446
source         | traffic
start_at       | 2024-02-17 03:08:36+00
hour           | 2024-02-17 03:00:00+00
root_name      | chat_turn
model          | gpt-3.5-turbo-0613
n_spans        | 2
n_calls        | 1
input_tokens   | 776
output_tokens  | 569
cost_usd       | 0.002302000000
revision       | 1
```

**3. The `mart.cost_hourly` group.** The group key is hour, source, feature, tenant, prompt version
and model. The trace belongs to the 03:00 group, which holds 4 traces.

```text
          hour          | traces | calls | input_tokens | output_tokens |    cost_usd
------------------------+--------+-------+--------------+---------------+----------------
 2024-02-17 01:00:00+00 |      2 |     2 |         1536 |          1329 | 0.004962000000
 2024-02-17 02:00:00+00 |      4 |     4 |         3572 |          3590 | 0.012538000000
 2024-02-17 03:00:00+00 |      4 |     4 |         3104 |          2908 | 0.010472000000
```

**4. The `mart.cost_daily` group.** Spark and `load-daily` build this row from the same span
files. The daily row equals the sum of the three hourly rows above.

```text
    day     | traces | calls | input_tokens | output_tokens |    cost_usd    |   hourly_sum
------------+--------+-------+--------------+---------------+----------------+----------------
 2024-02-17 |     10 |    10 |         8212 |          7827 | 0.027972000000 | 0.027972000000
```

**5. The price row.** The modeler uses the price that is valid at the call start. Prices are
insert-only. Cost per call is `(776 x 1.50 + 569 x 2.00) / 1,000,000 = 0.002302`. This matches
the `mart.trace` row.

```text
price_id          | 2
model             | gpt-3.5-turbo-0613
min_prompt_tokens | 0
valid_from        | 2023-06-13 00:00:00+00
input_per_mtok    | 1.500000
output_per_mtok   | 2.000000
source_card       | oa-3
```

## Design choices

### Exactly-once landing

![Exactly-once landing](docs/figures/exactly-once.png)

RabbitMQ streams give at-least-once delivery, and the lander can crash at any step. The file name
holds the first and last stream offset. The lander writes a `.tmp` file and renames it. Then it
commits the offsets and the file rows to Postgres in one fenced transaction. It acks only after
the commit. Readers use only files that are in the manifest, so a crash leaves no double span. The
check: the commit gap `spans_decoded - spans_landed - spans_dup - spans_invalid` is 0 over 178,974
spans ([04-close-oracle.txt](docs/evidence/M3.1/04-close-oracle.txt)). The `lander_crash` drill
passes 8 of 8 ([07b-drills-fixed.txt](docs/evidence/M3.1/07b-drills-fixed.txt)).

### Late spans

![Trace close and late-span restatement](docs/figures/late-span.png)

A span can arrive after its trace closed. Then the trace row lacks that span. The modeler
closes a trace by event time, not by the clock: the watermark must pass the last span end plus 3
minutes. A late span lands in a later file. The modeler then restates the trace with a higher
`revision` and rebuilds the hours that it touches. The figure uses example times. The check: the
`late_child` drill ends with `revision` 2, both calls priced ($0.000300), and `late_spans` 1. It
passes 5 of 5 ([07b-drills-fixed.txt](docs/evidence/M3.1/07b-drills-fixed.txt)).

### Hourly and daily reconcile

![Hourly versus daily](docs/figures/reconcile.png)

Two paths build cost: the modeler for each hour and Spark for each day. Two code bases can drift
apart. Both paths call one pure function, `telemetry.trace.build`. It removes duplicate spans,
finds the root, counts only leaf calls, and applies the price at call start. Two checks compare
the results. A parity query found 0 differing groups of 2,416
([05-daily.txt](docs/evidence/M3.1/05-daily.txt)), and the `hourly_vs_daily` check passes
([10-after-drills.txt](docs/evidence/M3.1/10-after-drills.txt)). A separate recompute, `oracle/invoice.py`,
imports nothing from `src/`. It matches $3,206.6387085 with a difference of 0 for every model
([04-close-oracle.txt](docs/evidence/M3.1/04-close-oracle.txt)).

## Evals

![The eval loop](docs/figures/eval-loop.png)

The eval loop freezes a dataset version and runs two prompt versions over it. A Claude Sonnet 5.5
judge scores each answer on three binary items: `answers_request`, `correct` and `coherent`. The
target came before any run: Cohen's kappa of 0.7 or more against human labels. The human
label is a HelpSteer2 attribute of 3 or more. Each label set holds 300 rows.

| Judge and rubric | Label set | `answers_request` | `correct` | `coherent` |
|---|---|---|---|---|
| Sonnet 5.5, r3 (the gate judge) | hs2-val-300-s3 | 0.306 [0.215, 0.396] | 0.190 [0.115, 0.268] | 0.374 [0.182, 0.553] |
| Opus 5.5, r3 | hs2-val-300-s3 | 0.273 [0.193, 0.353] | 0.232 [0.156, 0.311] | 0.367 [0.201, 0.524] |

The brackets are 95% bootstrap intervals. Source: [calibration.md](docs/evidence/M1.10/calibration.md).
Five calibration runs on three label sets gave kappa from 0.141 to 0.384. No run reached 0.7.

**Gate rule.** The gate gates only items with kappa of 0.7 or more under the judge
fingerprint. For each gated item, `delta` is the new prompt's pass rate minus the old prompt's
pass rate. A paired bootstrap gives its 95% interval. The gate fails if a gated item has a
`ci_high` below 0 and a `delta` of -0.03 or less. The gate also fails if no item is gated.
Because no item reaches 0.7, no item is gated and the gate fails closed. The runs below use the
`--informational` flag, which still judges and reports the deltas.

| Item | kappa | Planted prompt: delta [95% CI] | No-change prompt: delta [95% CI] |
|---|---|---|---|
| `answers_request` | 0.306 | -0.141 [-0.171, -0.110] | 0.000 [-0.022, 0.022] |
| `correct` | 0.190 | -0.043 [-0.074, -0.013] | -0.032 [-0.057, -0.008] |
| `coherent` | 0.374 | +0.172 [0.138, 0.205] | -0.018 [-0.040, 0.006] |

Sources: [gate-planted.json](docs/evidence/M3.1/gate-planted.json),
[gate-noop.json](docs/evidence/M3.1/gate-noop.json), [08-gate.txt](docs/evidence/M3.1/08-gate.txt).
Both runs exit 1 with the verdict `fail (no gated item)`. The planted prompt is the only run with
a clear signal on `answers_request`, and the no-change control stays at 0.000 there.

The no-change control has a false positive on `correct`: delta -0.032 with the interval below 0.
The gate rule would fail it if `correct` were gated. The bootstrap resamples items only. It
does not cover the variance of answer generation. This is the reason that `correct` stays
ungated, and the reason that kappa 0.190 is not good enough.

## Failure drills

Each drill injects one fault, then checks the result against the clean run. All five pass on the
fixed harness. The first run found four defects in the drill code and one in the pipeline: the
monitor stopped when Postgres went down. All five are fixed, and the rerun passes. The first
run is in [07-drills.txt](docs/evidence/M3.1/07-drills.txt). The rerun is in
[07b-drills-fixed.txt](docs/evidence/M3.1/07b-drills-fixed.txt) and
[07c-rmq-restart.txt](docs/evidence/M3.1/07c-rmq-restart.txt).

| Fault | What the drill does | Check | Result |
|---|---|---|---|
| Late child span | Exports the second call of a 2-call trace after the trace closed | `revision` 2, both calls priced, `late_spans` 1, 2 calls in `cost_hourly` | PASS 5/5 |
| Mid-month price change | Adds a drill price from the 15th, reprices February, then undoes it | Days before the 15th unchanged, days from the 15th at the drill rate, undo restores, `drill_priced` 0 | PASS 5/5 |
| Postgres down | Stops `ltw-postgres` during a day replay | Trace count 4,517 equals `turns_sent`, 0 spans dropped, stream backlog 0 | PASS 5/5 |
| Lander crash | Kills the lander with `kill -9` during a file write | Trace count 5,108 equals `turns_sent`, cost $155.1031915 equals the clean run, `landing_orphans` lists all 26 unmanifested span files (7 from this kill, 19 from the earlier `pg_down` runs) | PASS 8/8 |
| RabbitMQ restart | Restarts `ltw-rabbitmq` during a day replay (2024-03-15) | Trace count 5,441 equals `turns_sent`, 0 spans dropped, stream backlog 0 | PASS 5/5 |

The drill code is in `scripts/drills/`. The `make drill` command in [Run it](#run-it) starts one.

## Honest misses

| Miss | Detail | Evidence |
|---|---|---|
| The judge does not agree with people well enough | The final rubric reached Cohen's kappa 0.306 (`answers_request`), 0.190 (`correct`) and 0.374 (`coherent`). The target is 0.7, fixed before any run. No item can gate, so the gate fails closed, also on a no-change prompt. The deltas are reported as ungated. | [calibration.md](docs/evidence/M1.10/calibration.md), [decisions.md](docs/decisions.md) (D-020) |
| The gate costs too much | A fresh gate run costs $18.62 (baseline $7.90, candidate $10.71). The guard is $15. Each item carries the whole conversation: 5,812 input tokens on average against 450 planned. The judge is about 90% of the cost. | [09-slo.txt](docs/evidence/M3.1/09-slo.txt), [00-summary.md](docs/evidence/M3.1/00-summary.md) |
| The no-change control fails on `correct` | `correct` moved by -0.032 with no prompt change. The item stays ungated. | [gate-noop.json](docs/evidence/M3.1/gate-noop.json) |
| The phone pattern misses one separator | The Collector (RE2) and the lander (Python) share the digit class `\p{Nd}` and the separators `[\t\n\f\r\p{Zs}.-]` plus escaped `\n`, `\r` and `\t`. A phone number split by a line separator (U+2028) passes both. | [fix-writepath-r2.txt](docs/evidence/M3.1/fix-writepath-r2.txt) |
| One very large span is refused | The producer splits each export at 8 MiB of string attributes. A single span above the Collector's 20 MiB request limit still goes alone, and the Collector refuses it. The largest February 2024 content was 622,562 bytes. | [fix-writepath-r2.txt](docs/evidence/M3.1/fix-writepath-r2.txt), [design.md](docs/design.md) |
| Landing orphans after crashes | A killed lander, or a Postgres outage before the commit, leaves files that are not in the manifest. The `pg_down` and `lander_crash` drills left 26 span files and 26 payload files on 2024-03-06, 2024-03-10 and 2024-03-11. `make dq` warns. February has none. | [00-summary.md](docs/evidence/M3.1/00-summary.md) |
| The batch processor is deprecated | Collector 0.167.0 marks the `batch` processor as deprecated. This project still uses it. The replacement, `queue_batch`, is beta for traces. | [batch processor README v0.167.0](https://github.com/open-telemetry/opentelemetry-collector/blob/v0.167.0/processor/batchprocessor/README.md), [queue_batch README](https://github.com/open-telemetry/opentelemetry-collector/blob/v0.167.0/processor/queuebatchprocessor/README.md) |

## Run it

**Prerequisites.** You need Docker with Compose v2, GNU make, curl, [uv](https://docs.astral.sh/uv/),
git and Python 3.12 or newer. The live agent and the
evals need an Anthropic API key. The replay does not.

**Data.** Run `make data`. It downloads the two public datasets from Hugging Face (about 3.3 GB)
into `data/raw/`. It keeps a file that already has the remote size. The replay reads
this layout:

```text
data/raw/wildchat/train-00000-of-00014.parquet ... train-00013-of-00014.parquet
data/raw/helpsteer2/train.jsonl.gz
data/raw/helpsteer2/validation.jsonl.gz
```

**Environment.** Copy `.env.example` to `.env`. Put these keys in it. Compose has a dev-only
default for each password. Never commit `.env`.

```text
ANTHROPIC_API_KEY    GITHUB_TOKEN (only for make status)
POSTGRES_USER        POSTGRES_PASSWORD
LTW_APP_PASSWORD     LTW_READER_PASSWORD      LTW_PAYLOAD_PASSWORD
RABBITMQ_DEFAULT_USER    RABBITMQ_DEFAULT_PASS    GRAFANA_ADMIN_PASSWORD
```

**Start.**

```bash
uv sync --locked
cp .env.example .env     # then edit it
make up                  # Postgres, RabbitMQ, Collector, Grafana; builds the app image
make migrate             # create the schemas and tables
make prices              # load the price table into ref.price
make run                 # start the lander and the modeler
```

**Replay a day.** The replay prints `turns_sent`, `spans_dropped` and `export_failures`. A day
is closed when `mart.trace` counts `turns_sent` traces for that day and the modeler logs
`still_open=0`.

```bash
make replay DAY=2024-02-17
```

**Build the daily mart.** Spark runs in a container. `load-daily` runs on the host and needs the
app role in the DSN. Use the value of `LTW_APP_PASSWORD`.

```bash
PG_DSN=postgresql://ltw_app:<LTW_APP_PASSWORD>@127.0.0.1:55432/ltw \
  make daily DAY=2024-02-17 SOURCE=traffic
```

**Check the data.** `make dq` runs the 19 checks in `dq/checks/` and prints one line for each.

```bash
PG_DSN=postgresql://ltw_app:<LTW_APP_PASSWORD>@127.0.0.1:55432/ltw \
  LTW_LAKE=$PWD/data/lake LTW_PAYLOADS=$PWD/data/payloads LTW_DATA=$PWD/data \
  LTW_EVALS=$PWD/data/evals make dq
```

**Run a failure drill.** The replay drills need a reset stack: the day must hold 0 traces first.
See [docs/runbook.md](docs/runbook.md) for the reset and for each drill.

```bash
make drill NAME=late_child
make drill NAME=pg_down ARGS='--day 2024-03-10'
```

**Run the gate.** This calls the Claude API and costs money: $18.62 for a fresh two-prompt run
([08-gate.txt](docs/evidence/M3.1/08-gate.txt)). It needs `ANTHROPIC_API_KEY`, `PG_DSN`,
`LTW_EVALS` and `LTW_PAYLOADS`. Freeze a dataset version once. Record the judge calibration
once. Then run the gate.

```bash
export LTW_EVALS=$PWD/data/evals LTW_PAYLOADS=$PWD/data/payloads
uv run python -m evals freeze --dataset wildchat-en \
  --start 2024-02-01T00:00:00Z --end 2024-03-01T00:00:00Z
uv run python -m evals record docs/evidence/M1.10/calibration-hs2-val-300-s3-r3.json
uv run python -m evals gate --dataset wildchat-en --version 1 \
  --baseline-prompt assistant-v1 --candidate-prompt assistant-v2-planted \
  --rubric r3 --label-set hs2-val-300-s3 --budget 20 --informational \
  --out gate-planted.json
```

**Open Grafana.** Go to <http://127.0.0.1:3300>. The user is `admin`. The password is
`GRAFANA_ADMIN_PASSWORD`. The dashboard is `LLM telemetry warehouse (AI-12)`. Set the time range
to a replayed day, for example 2024-02-17.

**Stop.** `make down` stops the stack. It keeps the volumes.

## Data and licences

| Data | Use | Licence |
|---|---|---|
| [WildChat-1M](https://huggingface.co/datasets/allenai/WildChat-1M) | Replay traffic, February 2024 | ODC-BY |
| [HelpSteer2](https://huggingface.co/datasets/nvidia/HelpSteer2) | Human labels for judge calibration | CC-BY-4.0 |
| Model prices | `ref.price`: Anthropic ([pricing page](https://platform.claude.com/docs/en/about-claude/pricing#model-pricing)) and OpenAI ([function calling update](https://openai.com/index/function-calling-and-other-api-updates/), [DevDay](https://openai.com/index/new-models-and-developer-products-announced-at-devday/), [embedding update](https://openai.com/index/new-embedding-models-and-api-updates/)) | Public price lists; each row keeps its source URL and date |

Credit: AI2 for WildChat and NVIDIA for HelpSteer2. WildChat moved from the AI2 ImpACT licence to
ODC-BY in June 2024. Read the ODC-BY attribution terms before you
redistribute data. Prompt and answer text goes only to the restricted payload store, never to
Postgres, and it is not in this repository. Source cards: [datasets.md](docs/sources/datasets.md),
[openai-prices.md](docs/sources/openai-prices.md).

## Repository layout

```text
src/genai/        GenAI span helpers          src/traffic/    WildChat replayer
src/assistant/    live Claude agent           src/telemetry/  lander, modeler, streams, daily
src/evals/        sampler, judge, gate        src/obskit/     alerts and checks library
src/dqkit/        data quality runner         dq/checks/      the 19 check files
spark/            daily job                   collector/      Collector config
sql/              migrations, modeler SQL     docker/         images and migration script
grafana/          provisioned dashboard       oracle/         independent invoice recompute
scripts/          drills, price loader, labels
tests/            unit and integration
docs/             design, decisions, interfaces, runbook, figures, evidence, sources
```
