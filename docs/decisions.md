# Decisions

Each record gives the decision, the reason, the rejected options and the condition that reverses it.
Code comments and the other docs cite these ids. Ids D-013, D-016 and D-021 are project-process
records and are not listed here.

## D-001 Replay month: WildChat-1M, February 2024

Measured per month over all 14 shards. February 2024 has 40,297 conversations and 88,902 turns (one
model call each). In this month the app moved GPT-3.5 traffic from `gpt-3.5-turbo-0613` to
`gpt-3.5-turbo-0125`: a real model migration that the cost marts must price per version. About 89k
calls and 180k spans replay in minutes on one laptop.

## D-002 Host ports

Postgres 55432, RabbitMQ 55672 and 15673, OTLP 4317 and 4318, Grafana 3300. Container prefix `ltw-`.
Reason: another local stack uses the default ports, and both stacks must run at the same time.

## D-003 Write path: lander files plus a periodic modeler

The lander writes hourly span Parquet and restricted payload Parquet, with offsets in the file names
and a fenced offset ledger. Every 30 s the modeler recomputes closed traces from the files.
Rejected: a modeler that reads the stream and keeps traces in memory (about 260 more lines, a second
dedup, state lost on a crash, about 1.6x the bytes read). Reverse if: trace close lag p95 > 480 s or
modeler pass p95 > 30 s. Design section 13.

## D-004 Span trees and deterministic replay ids

Replay: a `chat_turn` SERVER root and a `chat {model}` CLIENT leaf with zero duration (WildChat has
one timestamp per turn). Live: an `invoke_agent` root, then `chat`, `execute_tool` and `chat`.
Replay ids are the sha256 of `turn_identifier`, so a second replay deduplicates to no change.
Rejected: a single span with no root.

## D-005 Content goes to a restricted payload store

The lander moves message content to the payload store (kept 21 days, restricted) and keeps every
metadata span. The keep rule is a pure function of the span and its trace id. Rejected: Collector
tail sampling, because it drops metadata. Amended by D-015: content travels as JSON strings.

## D-006 `gen_ai.usage.input_tokens` includes cache tokens

Input tokens = Anthropic `input_tokens` + cache read + cache write. Cost subtracts the cache tokens
before it applies the input rate. This is a one-way door: every stored token count depends on it.
The producer also sends the uncached count explicitly.

## D-007 Event-time watermark per source, close after 3 minutes

W_s = max(least(span end, landed_at + 300 s)) per `service.name`. The 2024 replay and the 2026 live
agent never share a watermark. Each producer ends a run with an `ltw.end_of_run` span. A source with
E_s >= W_s is idle: every trace of that source closes and every hour is complete. Rejected: one
global watermark (live traffic would close the replay) and a 15-minute close (breaks the 10-minute
freshness target).

## D-008 Mart grain

`mart.trace` holds one row per closed trace; open traces are not stored. `mart.cost_hourly` and
`mart.cost_daily` group traces with n_calls > 0 by trace start hour or day (UTC), source, feature,
tenant, prompt version and model. A trace with more than one model is `mixed`. A trace with no root
or no call gets `unknown` values and is counted, never rejected. Reverse if: the first `mixed` trace
appears in real traffic; then add a table at (trace, model) grain.

## D-009 Insert-only price versions

`ref.price` is insert-only. A correction is a new row, and the newest `price_id` wins. The function
`ref.model_prices()` derives the validity ranges with `lead()`. The tier for a request is the largest
`min_prompt_tokens` that is not more than its input tokens. Rates are per 1M tokens, as `numeric`.
Old traces get the new price only through an explicit `modeler --reprice` over a time range. Drill
rows are read only with `include_drill = true`, and a default reprice undoes them.

## D-010 Judge rubric and gate rule

Three binary items from HelpSteer2: helpfulness, correctness and coherence, each true at >= 3.
Verbosity is the length-bias covariate. The gate fails when an item with judge-human kappa >= 0.7 has
a paired-bootstrap CI upper bound < 0 and a delta <= -0.03. With no such item, the gate fails closed.
A baseline run is reused only with the same judge fingerprint and status `done`.

## D-011 Dedup scope, no dead-letter stream

The lander deduplicates (trace_id, span_id) inside one flush. Every reader deduplicates with the same
tie-break: lowest offset, then file_id. An undecodable message: the lander commits the buffer before
it and exits 2; `--skip-offset N` needs N = next offset and records n_dlq = 1. Rejected: a seen-set
across flushes, and a dead-letter stream.

## D-012 Feature and tenant from real WildChat fields

Feature = GPT-4 or GPT-3.5 chatbot (from the model prefix). Tenant = country market. The prompt
version is constant for the replay. All three are labelled derived. `gen_ai.conversation.id` =
`conversation_hash`, which is real but not unique (228 groups measured). The live agent mints a uuid4.

## D-014 Image tags are proven by the engine

Every image tag in compose is proven by `docker pull`. A tag that does not pull is replaced.

## D-015 Content attributes are JSON strings, redacted in the Collector

Spike S-1 (`docs/evidence/M1.1/S-1.txt`, exit 1): the redaction processor 0.167.0 masks only string
attribute values. PII inside a structured `gen_ai.input.messages` value (an array of maps) arrived
unmasked. Decision: producers set the input and output messages as one JSON string. The Collector
redaction processor is the one central PII policy (configuration only, no masking code in the apps),
and the lander's leak scan finds what it misses. Rejected: masking in each producer (the policy is
spread over apps) and OTTL per nested path (fragile). This is a recorded deviation from
semconv-genai v0.1.0. Reverse if: a later Collector masks nested values (run S-1 again).

## D-017 Stack

Machine: Ubuntu 24.04 x64, 8 CPU, 15.6 GB RAM, no GPU. Job: about 89k calls a month, a peak of about
210 spans/s at 1,000x replay, one laptop. Fixed by the project: Python, RabbitMQ (no Kafka),
Postgres 17 on Docker, Spark for batch, no Flink, Airflow or dbt.

| Layer | Pick | Runner-up and why it lost | Reverse if |
|---|---|---|---|
| Span transport | OTel Collector contrib 0.167.0, rabbitmq exporter | own OTLP to AMQP bridge: more code to own | the exporter loses spans in a drill |
| Stream client | pika 1.5.1 | rstream 1.1.2: faster, but one vendor and no measured code to reuse | lander rate < 3x peak span rate |
| Warehouse | Postgres 17.12 | ClickHouse: better fit at 100x volume, not needed at 40 MB a month | panel p95 > 2 s or mart rows > 50M |
| Batch | Spark 4.3.0, one daily job | Polars: one day in seconds on one core | daily input stays < 1 GB and Spark is no longer required |
| Tokenizer | tiktoken 0.14.0 `cl100k_base` | none | - |
| LLM | Claude Haiku 5.5 (agent, gate generations), Sonnet 5.5 (judge) | - | - |

## D-018 Replay on export failure: stop loudly, rerun is idempotent

SDK 1.46.1 `force_flush` always returns True and drops failed batches, so the replayer cannot block
until a flush succeeds. Decision: the replayer counts `export_failures` and `spans_dropped`; a
non-zero count ends the run with exit 1. Recovery is a rerun of the same month: span ids are
deterministic (D-004) and the modeler deduplicates on (trace_id, span_id), so a rerun cannot double
the cost. Rejected: a custom exporter with retry and back-pressure.

## D-019 A span that breaks D-006 is unpriced, counted and alerted

A call with cache read + cache write > input tokens, or a token count outside the `int4` range, would
fail the `mart.trace` check constraint and stop every modeler pass. Decision: the modeler prices that
call as unpriced (cost null, counted in `n_unpriced`) and the `bad_usage` check and the monitor raise
a warn alert. Out-of-range counts are set to 0 on the call. Rejected: clamping the cache tokens
(hides a producer bug) and rejecting the file (blocks every later hour).

## D-020 Judge calibration: one last pre-registered attempt

Round 1: kappa 0.284 / 0.155 / 0.305. Round 2 (HelpSteer2 level definitions, fresh sample): 0.253 /
0.141 / 0.346. Decision, fixed before the run: rubric r3 = r2 plus few-shot anchors from the first
sample only, run with Sonnet 5.5 and with Opus 5.5, each measured once on a third sample of 300
unseen rows. Cost cap $8. The 0.7 target and the human thresholds do not move. If no item reaches
0.7, the gate fails closed and the regression run reports its deltas as "ungated, informational".
Consequence: a no-op change cannot pass the gate either. Rejected: a lower target, new human
thresholds, and more rubric rounds on seen samples.

## D-022 One extra gate run for the no-op control

The no-op run is the false-positive control for the planted-regression result. It ran once with the
v1 baseline reused. Measured gate cost: $18.62 per fresh run against the $15 design guard, a recorded
miss. Cause: items are whole conversations (mean 5,812 input tokens against 450 planned).

## D-023 Emit `gen_ai.usage.cache_write.input_tokens`; accept the old name

The GenAI conventions v0.1.0 CHANGELOG (line 56) renames `cache_creation` to `cache_write`, and the
tracer declares schema `semconv-genai-dev/0.1.0-dev`. The producer emits `cache_write`. Ingest maps
both names into one bucket; `cache_write` wins on conflict. Reverse if: a later release renames it
again.
