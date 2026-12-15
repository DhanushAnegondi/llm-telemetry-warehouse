# Design: AI-12 LLM telemetry warehouse and eval platform

Status: proposed, fix round 1 applied (M0.3, data-architect, runs 2026-12-14-M0.3 and 2026-12-14-M0.3-fix1). Gate:
`data-reviewer` (Neon) + Sol. ADRs: D-003..D-012 (architect) and D-015 (lead) in `ledger/decisions.md`. Formats and
samples: [interfaces.md](interfaces.md). DDL drafts: `sql/migrations/0001..0005`. Review response: section 23.

Labels on every number: **measured** (run on the real file or engine, command named), **cited** (source card id),
**est** (arithmetic on measured inputs), **unverified (S-n)** (a target or fact that spike S-n measures). Spike
results from M1.1 are in `docs/evidence/M1.1/S-*.txt`.

## 0. Goal and the smallest system that meets it

Answer "what did each feature, tenant and prompt version cost, and did quality drop" on real traffic, with numbers
that reconcile. Smallest system: 2 producers (`traffic`, `assistant`), 1 Collector, 1 stream, 3 loop services
(`lander`, `modeler`, `monitor`), Spark on demand, 15 Postgres tables in 4 schemas plus 1 price function and 1 view,
2 file trees (spans, restricted payloads) plus eval dataset files. No raw span row in Postgres.

## 1. Requirements and sizing

| Dimension | Value | Evidence |
|---|---|---|
| Freshness: trace completion to `mart.trace` | p95 < 10 min (live agent) | cited: spec SLO; our budget below is est, unverified (S-6) |
| Query latency | Grafana panels over `mart.*` < 2 s p95 | target, unverified (S-10) |
| Volume | replay month: 88,902 calls, 177,804 spans + 1 end marker; live: about 2,000 traces/run | measured (probe, below); live est |
| Availability, RTO/RPO | local dev stack; RPO 0 inside stream retention (7 d), RTO = rerun from files | inferred |
| Correctness | 0 duplicate spans in silver reads; month within 2% of invoice; leaf-only cost | cited: spec SLOs; targets, unverified until M3.1 (`trace_vs_gold`, `invoice_month`) |
| Retention | stream 7 d; payloads 21 d; span metadata files 400 d; marts kept | decided here (sections 4, 18) |
| PII classes | prompt and response text = personal; conversation id = pseudonymous; rest none | decided here (section 18) |
| Cost ceiling | Claude spend per gate run < $15 (guard), est $7.56 | est from cited prices (section 10) |

Measured on 2026-12-14 by a pyarrow + tiktoken probe over `data/raw/wildchat/train-00011-of-00014.parquet`, the only
shard holding 2024-02 rows (filter `timestamp` in [2024-02-01, 2024-03-01) UTC):

- 40,297 conversations, 88,902 turns (= model calls). `turn` p50 1, p95 7, p99 17, max 130.
- `conversation.timestamp` equals the last assistant message timestamp in 40,297 of 40,297 rows. Every user message
  has a null `timestamp` (88,902 of 88,902); the assistant message timestamp is the only event time per turn. Rows are
  therefore not in turn order: the replayer sorts all turns by turn event time (section 3).
- 65 turns of these conversations happen on 2024-01-30..31, so event time in February holds 88,837 calls
  (gpt-4-1106-preview 66,140, gpt-3.5-turbo-0613 7,536, gpt-3.5-turbo-0125 15,161).
- `turn_identifier`: 88,902 distinct over 177,804 messages: one id per turn, shared by its user and assistant message.
- `conversation_hash`: 39,012 distinct over 40,297 conversations; 228 hash groups (1,513 rows) whose members have
  different first `turn_identifier`s and the same first user text. The hash is real but not unique.
- Model switch: last gpt-3.5-turbo-0613 turn 2024-02-17 03:08:36Z, first gpt-3.5-turbo-0125 turn 2024-02-16
  21:41:49Z (5.5 h overlap).
- Turns per event hour: p50 119, p99 281, max 375 over 709 hours (every hour has turns). Gap between turns of one
  conversation: p50 125 s, p95 2,723 s.
- Text bytes: user 160,863,877, assistant 169,863,165. Full history resent per call: total 1,135,547,314 bytes,
  p50 5,229, p95 52,310, p99 121,710, max 622,562 bytes per call.
- Countries 123 (24 null). Languages 68 (English 29,383 conversations). `toxic` true 0; `redacted` true 431.
- Rebuilt usage (cl100k_base, cookbook count, no system prompt): gpt-4-1106-preview input 216,724,131 / output
  32,548,475 (February event time; 216,914,659 / 32,577,618 counted the 65 January turns too, M1.2); gpt-3.5-turbo-0613 5,832,768 / 3,081,751; gpt-3.5-turbo-0125 14,826,086 / 4,429,492 tokens. Calls whose
  rebuilt input exceeds the model context window: 0. Output tokens per call p50 414, p90 866, p95 1,018, p99 1,514.
- **Corrected by M1.2 fix1 (turn event time, shards 11-13; docs/evidence/M1.2/usage_totals.txt):** the replay
  month is 89,336 calls: gpt-4-1106-preview 66,537 (input 219,393,461 / output 32,782,956), gpt-3.5-turbo-0613 7,536
  (5,832,768 / 3,081,751), gpt-3.5-turbo-0125 15,263 (15,225,553 / 4,459,992). The probe above filtered on the
  conversation timestamp (its last turn) and missed 499 February turns of conversations that end in March. Longest
  conversation span 34 d 2.3 h. These figures supersede the call and token counts above.
- Probe peak RSS 2.06 GB, 43 s wall (whole shard in memory): M1.2 reads row groups, not the shard.

Sizing (est): 1x = one replay month + one live run. Span metadata about 600 bytes per span in Parquet: 107 MB per
month. Payload text per month 1.31 GB before sampling and compression; kept share about 35% (section 4) = 460 MB raw.
10x: 1.1 GB metadata, 4.6 GB payloads. Postgres: about 89k `mart.trace` rows per month, about 40 MB with indexes; 3
years = 3.2M rows, 1.4 GB. Replay speed default 1,000x: a month in 42 min wall, peak 375 turns per event hour = 105
turns/s = 210 spans/s.

## 2. Datasets: grain, key, single writer, readers

| Dataset | Grain and key | Single writer | Readers |
|---|---|---|---|
| stream `otlp_spans` | one AMQP message = one OTLP `ExportTraceServiceRequest`; key: stream offset | Collector `rabbitmq` exporter | `lander` |
| landing spans (Parquet, bronze) | one span occurrence; (trace_id, span_id) not unique (duplicates by design); file key (kind, source, event hour, first, last offset) | `lander` | `modeler`, Spark `daily`, dqkit |
| payload store (Parquet, restricted) | one content attribute of one span occurrence; (trace_id, span_id, attr) not unique | `lander` (writes and expires) | `evals.sampler`, `monitor` (leak scan, read-only) |
| `ops.stream_commit` | one lander flush; PK (consumer_id, stream, first_offset); span counts per flush | `lander` | `lander`, `monitor` |
| `ops.landing_file` | one landed file; PK file_id, unique path | `lander` (inserts; deletes expired payload rows) | `modeler`, `daily-inputs`, dqkit, `monitor` |
| `ops.job_watermark` | one row per key; PK job | `modeler` (`modeler.file_id`, `modeler.open_from.<source>`) | `modeler`, `monitor` |
| `ref.price` (insert-only) | one recorded price version; PK price_id; effective key (provider, model, min_prompt_tokens, valid_from), newest price_id wins | `make prices` (seed loader, M1.2); drill harness inserts `drill` rows | `ref.model_prices()` |
| `ref.model_prices(include_drill)` function and `ref.model_price` view | one effective version with `valid` tstzrange, derived, cannot overlap | derived | `modeler`, `daily-inputs`, oracle (M3.2), Grafana |
| `mart.trace` | one closed trace; PK trace_id | `modeler` | Grafana, `evals.sampler`, dqkit, `monitor` |
| `mart.cost_hourly` | one (hour, source, feature, tenant, prompt_version, model) over closed traces with n_calls > 0 | `modeler` | Grafana, dqkit, `monitor` |
| gold `llm_calls` (Parquet) | one priced model call with its trace's attribution; key (trace_id, span_id) unique | Spark `daily` | `load-daily`, dqkit |
| `mart.cost_daily` | one (day UTC, source, feature, tenant, prompt_version, model) | `load-daily` | Grafana, dqkit, `monitor`, invoice check |
| eval dataset files | one item; key item_id = trace_id hex; immutable per (dataset, version) | `evals.versions` | `evals.gate`, `evals.judge` |
| `eval.dataset_version` | one immutable version; PK (dataset, version); only `deleted_at` may change | `evals.versions` | `evals.*`, dqkit |
| `eval.judge_version` | one judge fingerprint; PK fingerprint; insert-only | `evals.judge` | `evals.*`, dqkit |
| `eval.calibration` | one (fingerprint, rubric_item, label_set); insert-only | `evals.calibrate` | `evals.gate`, Grafana |
| `eval.run` | one generation + judging run; PK run_id | `evals.gate` | `evals.gate`, Grafana, `monitor` |
| `eval.judgment` | one (run_id, item_id, rubric_item) | `evals.judge` | `evals.gate`, Grafana, `monitor` |
| `ops.alert`, `ops.metric`, `ops.dq_result` | copied from data-contract-gate, same keys | `obskit.sink` (alert), each service (its own metric rows), `dqkit` | Grafana (`ltw_reader`), `monitor` |

Consistency: marts are exactly-once in effect (at-least-once delivery, recompute from deduplicated files, upsert by
key). Readers see a closed trace and the hour rows it changed in the same transaction (de-design rule 11).

## 3. Span contract (question 1)

Decision: two trees, deterministic ids for the replay, GenAI semconv v0.1.0 names (cited genai-1..14), with one
recorded deviation: content attributes are JSON strings (D-015, section 4). Rejected: one `chat` span per turn with no
root (orphan detection and leaf-only rollup would never be exercised by 89k of 91k traces).

(a) Replayed WildChat turn (service.name `traffic`):

```
chat_turn                         kind SERVER  start = end = turn event time
└── chat {request_model}          kind CLIENT  start = end = turn event time   (priced leaf)
```

Both spans have zero duration: WildChat logs one timestamp per turn (measured). Replay latency is not reported;
latency metrics come from the live agent only. `traffic.turns` yields every turn of the month sorted by (turn event
time, turn_identifier), never row order, so replayed event time only moves forward. Ids: trace_id = first 16 bytes of
sha256(`wildchat-1m:` + turn_identifier); span_id = first 8 bytes of sha256(trace_id + `chat_turn` or `chat`), set by a
custom SDK `IdGenerator` (S-5 PASS). A second replay of the month yields the same keys and dedups to no change.

(b) Live agent (service.name `assistant`, real time, Claude Haiku 5.5):

```
invoke_agent ltw-assistant        kind INTERNAL  root
├── chat claude-haiku-5-5         kind CLIENT    priced leaf, asks for the tool
├── execute_tool {tool_name}      kind INTERNAL  runs on a ThreadPoolExecutor worker
└── chat claude-haiku-5-5         kind CLIENT    priced leaf, final answer
```

Context crosses the thread pool explicitly: the submit wraps the call in `contextvars.copy_context().run`
(`ThreadPoolExecutor.submit` does not copy context vars). The broken-propagation drill turns the copy off: the tool
span then starts a trace of its own. Ids are random (SDK default).

End of run: both producers end with `force_flush()` and then one span `ltw.end_of_run` (root, kind INTERNAL, no
`gen_ai.*`, start = end = the producer's clock: last turn time for the replay, wall time for the live agent),
flushed again. It tells the modeler that the source is idle (section 7). There are no periodic heartbeats.

Attributes set (semconv): `gen_ai.operation.name` (`chat`, `invoke_agent`, `execute_tool`), `gen_ai.provider.name`
(`openai`, `anthropic`), `gen_ai.request.model`, `gen_ai.response.model` (live: the API `model` field, cl-6; replay:
equal to the request model, WildChat stores the pinned version), `gen_ai.response.id` (live only),
`gen_ai.response.finish_reasons` (live only), `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`,
`gen_ai.usage.cache_read.input_tokens`, `gen_ai.usage.cache_write.input_tokens` (ingest also reads the deprecated `cache_creation` spelling; renamed in semantic-conventions-genai v0.1.0, genai-11), `gen_ai.conversation.id`,
`gen_ai.agent.name`, `gen_ai.tool.name`, `gen_ai.tool.call.id`, `gen_ai.tool.type`, content attributes in section 4.
Tracer `schema_url` = `https://opentelemetry.io/schemas/semconv-genai-dev/0.1.0-dev` (genai-3). Older names
(`gen_ai.system`, `gen_ai.usage.prompt_tokens`) are not read: both producers are ours.

`input_tokens` includes cache reads and writes (genai-10). Anthropic `usage.input_tokens` excludes them (cl-1), so
`genai.record_usage` sets `gen_ai.usage.input_tokens = uncached_input_tokens + cache_read +
cache_write` (D-006). A call that failed before usage came back (status ERROR) has no usage
attributes.

App attributes, set on the root and on every priced leaf (an orphan leaf still carries its attribution):

| Attribute | Replay value, from a real WildChat field | Live value | Label |
|---|---|---|---|
| `app.feature` | `wildchat-gpt4` or `wildchat-gpt35` from `model` prefix: WildChat ran a GPT-4 and a GPT-3.5 chatbot (ds-4) | `assistant` | derived |
| `app.tenant` | `country` (market), `unknown` when null | `internal` | derived: a market, WildChat has no tenants |
| `app.prompt_version` | `wildchat-unknown` (WildChat publishes no prompt) | `assistant-v1`, `assistant-v2` | real for live, constant for replay |
| `gen_ai.conversation.id` | `conversation_hash` (real; not unique, measured) | uuid4 the agent mints per conversation | real / ours |
| `app.turn_index` | position of the turn in `conversation` (1-based) | 1 | real |
| `app.language` | `language` of the turn | `English` (prompt source) | real |
| `app.toxic`, `app.redacted` | turn `toxic`, `redacted` | false, false | real |
| `app.usage_source` | `rebuilt:tiktoken-cl100k_base:cookbook` | `provider` | label of how usage was obtained |
| resource `app.replay_run` | replay run id, e.g. `r-2024-02-a` | absent | ours |

Not emitted: `hashed_ip`, `state`, user-agent and accept-language and anything derived from them (no reader, cut in
fix round 1), moderation blocks.

Usage rebuild for a replayed turn (M1.2, `traffic.usage`): messages = every earlier user and assistant message of the
conversation plus the current user message (full history resent each turn). Input tokens = sum over messages of
(3 + tokens(role) + tokens(content)) + 3 for the reply priming; +1 per `name` field, and WildChat has none. Output
tokens = tokens(assistant content). Cache read and write = 0 (A-7). Encoding `cl100k_base` for all three models
(oa-7). No system prompt (A-6). Every page that shows replay cost says "tokens rebuilt with tiktoken, WildChat stores
no usage".

Replay pacing and SDK loss (the SDK side of a broker or Collector outage): `BatchSpanProcessor` drops spans with a
warning when its queue is full (py-4). The replayer sets `max_queue_size` 8,192 and calls `force_flush(30 s)` after
every 1,000 turns (2,000 spans < 8,192); while a flush returns false it retries and sends nothing, so an outage blocks
the replay instead of overflowing the queue. A logging handler on the `opentelemetry.sdk` logger counts every
"dropping" and every export failure; the replay summary prints `turns_sent`, `spans_dropped`, `export_failures`, and
the end-to-end check is `mart.trace` count = `turns_sent` with `spans_dropped` reported beside it, never silent. S-2
(PASS, one run): with exporter `retry_on_failure` on, a RabbitMQ restart mid-send gave 40 sent, 40 received once,
0 lost, 0 duplicates. The live agent uses the same handler and prints the same counters.

## 4. Content, PII and the payload store (question 2)

Decision (D-015, lead, after S-1): producers set `gen_ai.input.messages`, `gen_ai.output.messages`,
`gen_ai.system_instructions`, `gen_ai.tool.call.arguments`, `gen_ai.tool.call.result` as JSON strings (the structured
value of genai-14, serialized), with `SPAN_ONLY` capture. Recorded deviation: semconv-genai v0.1.0 requires structured
AnyValue and removed the JSON-string fallback on spans (genai-14). Why: S-1 (exit 1) showed the redaction processor
0.167.0 masks only string attribute values; PII nested in the structured value arrived unmasked. Rejected: masking in
each producer (policy spread over apps), OTTL per nested path (fragile), the log event (spans-only pipeline,
genai-13). Reverse: a later Collector masks nested values (rerun S-1).

Redaction: Collector `redaction` processor, `allow_all_keys: true`, `blocked_values` = email and phone regexes,
`summary: info` (col-10). This is the one PII policy. The regex list lives once, in `collector/config.yaml`;
`telemetry.pii.patterns()` reads it from there for the lander scan, the eval redaction and the monitor leak scan.

Lander split: every content attribute leaves the span row and goes to the payload store after `json.loads`; a value
that is not valid JSON is stored as a JSON string literal and counted (`content_not_json`). The span row keeps
`payload_kept` and `content_bytes`. The lander scans the text parts it keeps with the shared patterns: a hit is a
Collector miss; it is masked (`****`) before the write and counted (`lander_pii_hits`, page). WildChat text is already
Presidio-redacted (ds-3); the PII drill injects synthetic addresses and numbers.

Payload sampling (keep every metadata span; keep a payload when any rule holds; pure function of the span and its
trace_id, so a replay decides the same way):

1. `source = assistant` (all live payloads; small).
2. span status ERROR.
3. `app.redacted` or `app.toxic` true.
4. output tokens >= 1,018 (p95, measured) or `app.turn_index` >= 8 (above p95 7, measured).
5. `app.language` not English.
6. sha256(trace_id) first 8 bytes mod 100 < 20.

Kept share for the replay: est 35% of chat spans (20% by rule 6, plus rules 3-5; non-English is 27% of conversations,
measured); payload volume est 460 MB raw per month. In our trees only chat spans carry content in the replay and rule
1 keeps every live payload, so payloads of one trace are kept or dropped together. Rejected: Collector `tail_sampling`
(drops whole traces, metadata included, col-13).

Retention: payload files 21 days after `landed_at`; the lander deletes expired payload files and their manifest rows
once an hour (single writer); `monitor` only reads the oldest file's age and alerts. Stream 7 d; eval dataset files
180 d; span metadata files 400 d. Retention is by landing time, never event time (the replay's event time is 2024).

## 5. Collector and stream

Pipeline (traces): `otlp` receiver (4317/4318) -> `memory_limiter` (limit 400 MiB, spike 80 MiB, col-12) ->
`redaction` -> `batch` (send_batch_size 128, send_batch_max_size 128, timeout 1 s) -> `rabbitmq` exporter (default
exchange, routing key `otlp_spans`, OTLP protobuf, `durable: true`, `retry_on_failure.enabled: true`, credentials from
`RABBITMQ_DEFAULT_USER` / `RABBITMQ_DEFAULT_PASS`). `batch` is deprecated for traces and `queue_batch` is beta; the
rabbitmq exporter has no sending_queue, so `batch` stays (S-2).

Stream must exist first: the exporter waits for confirms but ignores `basic.return`, so a publish to a missing stream
looks successful and is lost. Compose runs a one-shot `streams` service (`python -m telemetry declare`) that declares
`otlp_spans` (`x-queue-type=stream`, `x-max-age 7D`, `x-max-length-bytes 20000000000`, rmq-1, rmq-2) and exits 0; the
Collector `depends_on` it with `condition: service_completed_successfully`. `monitor` pages when the stream is missing
(`Stream.exists`) and when the broker's unroutable counters (management API `/api/overview`, `message_stats`
`drop_unroutable` / `return_unroutable`, name unverified: S-7) rise. No Prometheus scrape.

Message size (S-3, measured): broker `max_message_size` 16,777,216 bytes; with batches of 128 spans the worst real
128-span case is 7.08 MB, under half the limit. No content cap is needed.

Retention 7 d >= detection 24 h + fix 3 d + catch-up (one month at the target 1,000 spans/s = 3 min, unverified S-4).
One Collector, one stream: offsets follow publish order; nothing downstream relies on span order.

## 6. Lander (question 3)

Reused shape from data-contract-gate (`rmq.Stream`, `ledger`, `landing.write_files`, fenced commit, manifest-only
reads). One instance: session `pg_try_advisory_lock(hashtext('lander'), hashtext('otlp_spans'))`; not granted: exit 4.

Loop: start at `ledger.next_offset` (max committed last_offset + 1); each delivery carries its offset in header
`x-stream-offset` as an int (S-5 PASS). Flush every 30 s, or at 20,000 spans, or at 64 MB of buffered content.

Decode (`telemetry.otlp.decode`, pure): `ExportTraceServiceRequest.ParseFromString(body)` (proto-6), walk
resource_spans -> scope_spans -> spans. Source = resource `service.name` (`traffic`, `assistant`; any other value is
landed under `source=other` and counted). Ids: 16 and 8 bytes; all-zero or wrong length = invalid, counted, dropped
(proto-3). Attribute parse rules: typed columns take `string_value`, `int_value`, `bool_value` or `double_value` as
named in interfaces section 4; a value of another type leaves the column null and is counted (`attr_type_errors`);
every other non-content attribute goes to `attrs_json` (rule in interfaces section 4); content keys go to payload
rows.

Undecodable body (a producer bug, not data): the lander first flushes and commits every buffered message before that
offset N, then pages and exits 2. `telemetry lander --skip-offset N` checks `N == next_offset` (else exit 2 and
nothing written) and commits the single offset N with `n_dlq = 1`, so the skip is on the ledger and nothing before N is
lost. Rejected: a DLQ stream (no replay command or breaker is worth building for one in-house producer).

Dedup: unit = (trace_id, span_id), keep the lowest stream offset, inside a flush only (counted as `spans_dup`).
Duplicates across flushes stay in bronze on purpose: every reader dedups on the same key with the same tie-break
(lowest stream offset, then lowest file_id). Conflicts (same key, different attributes) are counted where the full
dedup happens: in the modeler pass (`span_conflicts`), never in the lander. Rejected: a cross-flush seen-set (per-span
state in Postgres is raw span rows).

File layout (one file per flush, kind, source and event hour; event hour = UTC hour of span start):

```
$LAKE/spans/source={traffic|assistant|other}/event_date=YYYY-MM-DD/hour=HH/otlp_spans-{first:015d}-{last:015d}.parquet
$PAYLOADS/payloads/source=.../event_date=.../hour=HH/otlp_spans-{first:015d}-{last:015d}.parquet
```

Written as `.tmp`, then `os.replace`. `$PAYLOADS` is mounted only into `lander`, `evals` and `monitor` (never into
`modeler` or Spark); mode 0750, group `ltw-payload`.

Commit (one transaction): fenced `ops.stream_commit` insert with message counts (n_in = n_out + n_dlq) and span counts
(`spans_decoded = spans_landed + spans_dup + spans_invalid`, a table check), 0 rows inserted = a stale instance: exit
4; `ops.landing_file` rows for every file of the flush with `wm_end_ns` = max over the file's spans of least(end_ns,
landed_at_ns + 300 s) and `eor_ns` = max end_ns of its `ltw.end_of_run` spans (null if none); `ops.metric` rows
(payloads kept, `lander_pii_hits`, `attr_type_errors`, `content_not_json`). Then ack (credit only, rmq-3, rmq-5).

Crash points:

| Crash | State left | Next run |
|---|---|---|
| mid-write | `.tmp` file | ignored by readers; overwritten or listed by `landing_orphans` |
| after rename, before commit | files not in the manifest | ignored (manifest-only reads); offsets read again into new files; `landing_orphans` warns |
| after commit, before ack | committed | starts at next_offset; older redeliveries are skipped by `consume` |
| undecodable message at N | buffer before N committed, exit 2 | operator runs `--skip-offset N`; lander resumes at N + 1 |
| two instances | second fails the lock (exit 4); a zombie fails the fence (exit 4) | no double landing |

Replay safety: re-reading any offset range writes files whose spans dedup to the same set. Throughput target >= 1,000
spans/s on the replay mix, unverified (S-4).

## 7. Modeler (question 4)

One instance (session advisory lock `modeler`), loop every 30 s. A pass is a function of the manifest up to `N =
max(file_id)` read at the start, the effective prices, and the stored `ops.job_watermark` rows. No `now()` in any
value it writes except the audit column `closed_at`, set at first close and never updated.

Watermark per source s, all in event time: `W_s = max(wm_end_ns)` and `E_s = max(eor_ns)` over spans files of source s
with file_id <= N. The `least(end, landed_at + 300 s)` clamp (lander) stops one span stamped in the future from closing
every trace; the replay's past event times pass it untouched, so one rule serves Feb 2024 at 1,000x and Dec 2026 in
real time. Sources never share a watermark. Source s is **idle** when `E_s >= W_s`: its last run ended and nothing of
s landed after the end marker (a later run's spans move W_s past E_s).

Trace close: a trace closes when `W_s >= last_end + close_after` (close_after = 3 min of event time) or s is idle. So
the live agent's last traces close as soon as its end marker lands, and the replay's last traces close the same way.
Budget for the 10 min SLO (est): Collector 1 s + lander 30 s + modeler 30 s + 3 min = 4.5 min, unverified (S-6).
Rejected: the spec's 15 min example (breaks the SLO); wall-clock idle timeouts (a clock in the close rule).

Pass:

1. New files = manifest rows with `modeler.file_id < file_id <= N`. Window per source = hours from
   `modeler.open_from.<s>` (the first-span hour of the oldest trace left open by the last pass; initially the first
   landed hour) to hour(W_s). Candidate traces = traces in new files plus every trace in the window's files. Open
   traces are not stored: one still open is found again because `open_from` never moves past it, whatever its length.
2. Read spans files (metadata columns only) of each candidate's hours: [hour(first known span) - 1 h, hour(last known
   span) + 1 h], plus the stored row's [hour, hour(end_at)] for a trace already in `mart.trace`.
3. Pure core (`telemetry.trace.build`): dedup (trace_id, span_id) by lowest (stream_offset, file_id), counting
   `span_conflicts`; start = min start; last_end = max end; root = the span with no parent; orphan spans = spans whose
   parent_span_id is not in the trace, plus every span of a trace whose root is not an entry span (`chat_turn`,
   `invoke_agent`); depth; counts. `ltw.end_of_run` spans are never traces.
4. Attribution with sentinels, never rejected: feature, tenant, prompt_version, conversation_id, turn_index, language
   and flags come from the root, else from the earliest priced leaf, else `unknown` (text) or null (flags, turn).
   provider and model = those of the priced calls; several models = `mixed`; no priced call = `unknown`.
   usage_source = `none` when no span carries usage. A trace with no root or no call is counted in `orphan_spans` and
   `n_calls = 0`, and lands in `mart.trace` like any other.
5. Leaf-only cost: a priced call = an inference span (`gen_ai.operation.name` in chat, text_completion,
   generate_content) with no inference descendant. Parents never carry cost. Missing usage (an ERROR call) = 0 tokens,
   counted in `calls_without_usage` (ops.metric).
6. Point-in-time price per call (`telemetry.cost.pick_price`): the effective row with the same provider and response
   model (request model when absent), `valid @> call start`, and the largest `min_prompt_tokens <= input_tokens`
   (Haiku 5.5's per-request 100K tier, cl-4). Cost (`call_cost`, `Decimal`) = ((input - cache_read - cache_write) x
   input rate + cache_read x read rate + cache_write x write rate + output x output rate) / 10^6. A term with 0 tokens
   is 0 even when its rate is null; a term with tokens and a null rate, or no row at all, makes the call unpriced
   (`unpriced_calls + 1`, cost 0 for that call).
7. Close: one transaction upserts the closed traces into `mart.trace` (`on conflict (trace_id) do update ... where
   (measures) is distinct from (excluded measures)`, `revision = revision + 1` on change), rebuilds the touched hours
   of `mart.cost_hourly` from `mart.trace` where `n_calls > 0` (insert-select grouped, distinct-from guard, delete
   vanished groups), advances `modeler.file_id = N` and each `modeler.open_from.<s>`, and writes `ops.metric`
   (`modeler_pass_s`, `late_spans`, `restated_traces`, `span_conflicts`, `calls_without_usage`). Touched hours = for
   every trace written, the union of its previous stored `hour` (if any) and its new `hour`, so a late root that moves
   a trace to an earlier hour leaves no stale cost behind.

Late spans: a span whose trace is closed arrives in a new file; step 1 picks the trace, steps 2-7 recompute it from
all its spans, `revision` rises. Restatement window: 400 days (file retention).

Hour and day completeness (used by `daily-inputs`, not stored): hour H of s is complete when `W_s >= H + 2 h +
close_after` (one hour for the longest trace; `trace_too_long` warns over 1 h) or s is idle. A day is complete when its
24 hours are. A live run that ended with its marker therefore lets `make daily` run the same day; a later run on that
day makes it stale (`daily_stale`) and `make daily` runs again.

Prices: the modeler reads `ref.model_prices(false)`. A price change never edits a row (`ref.price` is insert-only,
section 14): a correction is a new row with the same effective key and a higher price_id. New traces take it at once.
Old traces are restated by an explicit command that `make prices` runs with the range it inserted: `telemetry modeler
--reprice --from T1 --to T2` adds every `mart.trace` row with `[start_at, end_at]` overlapping [T1, T2) to the
candidates, whatever its model (`mixed` included), and runs steps 2-7. Rejected: polling `max(recorded_at)` (an
in-place update escaped it in review; a range diff needs stored state).

Crash points: everything a pass writes is one transaction. Crash before commit: nothing written; the next pass reads the
same N and computes the same rows. Crash after commit: done. Two runners: the second blocks on the lock. A rerun of any
pass is a no-op by the distinct-from guard (`revision` unchanged).

## 8. Spark daily (question 5)

`make daily DAY=D SOURCE=s` once day D is complete for s (section 7). `telemetry daily-inputs` writes
`$LAKE/_daily/source=s/day=D/inputs-<N>-<P>.json`: the span files (path and file_id) of hours [D - 1 h, D + 1 d + 1 h)
with file_id <= N, and the effective prices `ref.model_prices(false)` with P = first 12 hex of the sha256 of that price
list. `spark/daily.py` reads exactly those files (session time zone UTC), dedups on (trace_id, span_id) by lowest
(stream_offset, file_id), groups by trace_id and calls the same pure core `telemetry.trace.build` per trace
(`applyInPandas`), keeps traces whose start is in D and have n_calls > 0, and writes gold `llm_calls` (one row per
priced call, with the trace's feature, tenant, prompt_version, model and start) to
`$LAKE/gold/llm_calls/source=s/day=D/run-<N>-<P>/`. A directory per (files, prices) input set, because overwrite is
not atomic (sp-7); a price-only rerun gets a new P. `telemetry load-daily --day D --source s --run <N>-<P>` upserts
`mart.cost_daily` for D grouped like `mart.cost_hourly` (refuses N below the stored `max_file_id`: exit 2), deletes
vanished groups, stores N and P. Spark never writes Postgres. Rejected: a second Spark implementation of leaf and
attribution rules (two definitions drift; the M3.2 oracle is the independent one).

Window limit (fix round 1): the window sees spans from D - 1 h on. A trace whose first span is earlier than D - 1 h
shows only its later spans, so its start is the first visible span and it is counted on D, while `mart.trace` (which
reads back from the stored hour) keeps the true start. This only happens for a trace longer than one hour, the same
limit as `trace_too_long`. Dropping traces with no visible root was rejected: a trace with a lost root (broken
propagation) is a real orphan and the hourly mart holds it. `inputs-<N>-<P>.json` lists `rows` per file; the job fails
and removes `_SUCCESS` when the rows it read differ from their sum. `load-daily` refuses a rebuild with no groups for a
day that has stored rows (exit 2), so the stored N is never lost. Test:
`test_a_trace_whose_start_is_outside_the_window_is_counted_on_its_first_visible_span`.

Agreement checks (dqkit): `hourly_vs_daily.error.sql` - for days whose stored N covers every manifest file of the day
and whose P equals the current price hash: the 24 `mart.cost_hourly` rows sum to the `mart.cost_daily` row per group,
exactly (numeric). Both marts hold only traces with n_calls > 0 and group by the trace's model (`mixed`, `unknown`
included), so a zero-call orphan trace or a mixed trace cannot make them differ. `trace_vs_gold.error.py` - per trace,
`mart.trace.cost_usd` = sum of gold `cost_usd`, token sums equal, and `count(*) = count(distinct (trace_id, span_id))`
in gold (duplicate spans in silver = 0). `daily_stale.warn.sql` lists days with newer files or a different price hash
than their daily run.

## 9. Invoice and reconciliation (question 6)

Replay month: the independent invoice is written by the M3.2 oracle (Neon) from the raw WildChat parquet and the price
cards, with no import from `src/`: one CSV row per pinned model with calls, input, output, cached tokens and cost for
turns with event time in [2024-02-01, 2024-03-01) UTC (88,837 calls, measured). WildChat records pinned versions, so
prices are per pinned version and the alias cutover day is not needed. Est invoice from the probe totals over all
88,902 turns: $3,146.48 + $14.91 + $14.06 = $3,175.45 (gpt-4-1106-preview $0.01/$0.03 per 1K, oa-5; 0613
$0.0015/$0.002, oa-3; 0125 $0.0005/$0.0015, oa-6).

Pipeline figure P = sum of `mart.cost_daily.cost_usd` for source `traffic`, day in February. Within 2%: |P - I| / I
<= 0.02 for the month total and for each model, I = invoice. Tokens are compared and reported. Both sides rebuild tokens
the same way, so the check measures pipeline loss, duplication and pricing, not tokenizer error against a real OpenAI
bill (none exists); the README says this.

Live agent: `assistant` appends one JSON line per API response to `$DATA/assistant/usage.jsonl` (response id, model,
the raw `usage` block with the 5m and 1h cache split, trace_id, span_id) before it ends the span. The oracle prices the
log independently; `assistant_usage.error.py`: the set of response ids in the log equals the set in gold, token sums
are equal, cost within 2% (cache reads and writes included, the only cached tokens of the project). The agent uses the
5-minute cache only (A-8); a 1h write in the log is a dq error, so the price table has one cache-write rate.

Mid-month price drill (scoped, undoable): the real move is a model migration (0613 to 0125 on 2024-02-16/17,
measured). The drill (1) saves the per-day cost of February, (2) inserts a `drill = true` row for gpt-4-1106-preview
from 2024-02-15 00:00Z, (3) runs `LTW_PRICE_DRILL=1 telemetry modeler --reprice --from 2024-02-01 --to 2024-03-01`
(the only process that reads `ref.model_prices(true)`; the loop and `daily-inputs` never do), (4) captures the
per-day cost: days 1-14 unchanged, days 15-29 = tokens x drill rate, (5) undoes with `telemetry modeler --reprice
--from 2024-02-01 --to 2024-03-01` (default prices), (6) checks the per-day cost equals step 1 and
`drill_priced.error.sql` (traces priced from a drill row) returns 0. The drill row stays in `ref.price` as audit and
is never read by default, so `invoice_month` is unaffected.

## 10. Evals (question 7)

Sampler (`evals.sampler`): population = closed traces with a kept payload, `app.language = English` (the assistant's
scope). Strata from real fields: feature, model, turn depth bucket (1, 2-3, 4-7, 8+), long output (output tokens
>= 1,018, the measured p95), redacted flag, error status. `toxic` is false on all 40,297 conversations (measured), so
it is reported as an empty stratum, not sampled. Allocation proportional with a floor of 10 per non-empty stratum,
seeded by the dataset name and version. Size 1,000 after dedup.

Redaction: the shared patterns again, then the leak scan must report 0 on the version's files.

Near-duplicates (`evals.dedup`): MinHash over the user text, lowercased and NFKC-normalised; word 3-gram shingles, or
character 5-grams when the text has no spaces; 128 permutations; `MinHashLSH` threshold 0.8 (es-4, es-5). Keep the
earliest (start_at, trace_id) per cluster. Measured motivation: 228 `conversation_hash` groups share the same first
user text.

Versions: `$EVALS/datasets/{dataset}/v{n}/items.parquet` + `manifest.json`, written once (`.tmp` then rename, refuse
if the directory exists), then one `eval.dataset_version` row with the file sha256, sampler parameters and source
window. The writer role can only insert and set `deleted_at`. Adding examples makes v{n+1}.
`eval_version_immutable.error.py` re-hashes the files against the stored sha256.

Judge: Claude Sonnet 5.5, one call per (item, response), structured JSON output with three binary items mapped from
the HelpSteer2 attributes where higher is better:

| Rubric item | Question to the judge | Human label from HelpSteer2 |
|---|---|---|
| `answers_request` | Does the response do what the prompt asks? | helpfulness >= 3 |
| `correct` | Is every factual statement correct? | correctness >= 3 |
| `coherent` | Is the response clear and self-consistent? | coherence >= 3 |

Thresholds are fixed here, before any judge run. Complexity is not used. Verbosity (higher = more detail) is the
length-bias covariate. An item whose human positive rate on the label set is outside [10%, 90%] is flagged
low-prevalence before the run (kappa is unstable there; `coherent` is the likely case).

Fingerprint: sha256 of (judge model id as returned in the API response `model`, sha256 of the judge prompt template,
rubric version, sampling parameters). Every judge call compares the response `model` with the registered one; a
mismatch stops the run (exit 3, `eval.run.status = blocked`).

Calibration (`evals.calibrate`): 300 HelpSteer2 validation rows, stratified on helpfulness, seed fixed (label set
`hs2-val-300-s1`); Cohen's kappa per item (es-1); 95% percentile bootstrap CI, 9,999 resamples, `method='percentile'`
(es-3); position bias: 100 HelpSteer2 prompts with two responses, pairwise "which is more helpful" in both orders,
consistency rate and first-position win rate with CIs (es-6); length bias: judge pass rate minus human pass rate in the
top versus bottom verbosity tertile, bootstrap CI. Target kappa >= 0.7 per item (spec; unverified, S-8); an item below
is rewritten and measured on a fresh 300 from the remaining 738 validation rows.

Regression gate (`evals.gate`): dataset version V replayed through the assistant with prompt v1 and v2 (Claude Haiku
5.5), both judged by one calibrated fingerprint F. Gated items = items with kappa >= 0.7 under F. Per gated item:
delta = pass rate(v2) - pass rate(v1) on the same items, paired bootstrap 2,000 resamples, 95% percentile CI. The gate
fails (exit 1) when any gated item has CI high < 0 and delta <= -0.03, and also fails closed when F has no gated item.
A v1 run is reused only when (V, prompt sha256, generation model id, judge fingerprint F) match and its status is
`done`. Planted regression: v2 answers in one sentence. No-op: v2 = v1 text, new tag. Runtime target < 20 min for
1,000 items at 16 concurrent calls, unverified (S-9).

Cost per gate run (est, cl-3, cl-4): Haiku 2,000 calls x (450 uncached input x $0.10 + 600 cached system x $0.01 +
500 output x $0.50) / 1M = $0.60; Sonnet judge 2,000 calls x (950 uncached x $2 + 800 cached x $0.10 + 150 output x
$10) / 1M = $6.96; total $7.56. Calibration once: 500 judge calls = $1.74. Input sizes are est from the measured mean
user text (1,809 bytes, about 450 tokens). Cost guard: stop at $15 per gate run, $5 per calibration run.

## 11. Observability (obskit) and DQ (dqkit) (question 8)

`monitor` loop (60 s, read-only on data) computes obskit checks from Postgres, the broker and the files and sends
alerts through `obskit.sink.alert`: `ops.alert` row (unique dedup_key) + log line + optional webhook
(`ALERT_WEBHOOK_URL`).

| Metric (obskit) | Computed from | Threshold | Severity |
|---|---|---|---|
| `orphan_span_rate` per source, last 24 event hours | `mart.trace.orphan_spans / n_spans` | > 0.1% warn, > 1% page (spec) | warn/page |
| `cost_vs_baseline` per feature per day | `mart.cost_daily` vs mean of 7 prior days | > +30% (spec) | warn |
| `output_tokens_p95` per prompt_version per day | `percentile_cont(0.95)` of `mart.trace.max_call_output_tokens` (pg-7) | > 1.5x the 7-day p95 | warn |
| `judge_pass_band` per (judge fingerprint, item) per day | `eval.judgment` joined to `eval.run` where status `done` | day outside the 7-day Wilson 95% band of the same fingerprint | warn |
| `stream_lag_s` | broker tail offset vs `ops.stream_commit`; age of the last commit when backlog > 0 | > 300 s | page |
| `stream_missing` | `Stream.exists('otlp_spans')` | missing | page |
| `unroutable` | management API `/api/overview` unroutable counters (S-7) | rises | page |
| `trace_close_lag_p95_s` (SLO) | live: `closed_at - end_at`; replay: `closed_at - landed_at` of the root file | > 600 s | warn |
| `modeler_pass_s` p95, last hour | `ops.metric` | > 30 s (D-003 reverse trigger) | warn |
| `payload_oldest_days` | `$PAYLOADS` walk | > 21 d (lander expiry not running) | warn |
| `pii_leak_hits` | patterns over payload files since the last scan and every eval version | > 0 | page |
| `lander_pii_hits` | `ops.metric` | > 0 (a Collector miss) | page |
| `attr_type_errors`, `content_not_json`, `span_conflicts`, `calls_without_usage` (non-error calls), `bad_usage_calls` (D-019) | `ops.metric` | > 0 | warn |

DQ checks (`dq/checks`, found via `DQ_CHECKS_DIR`, run by `make dq` and after `load-daily`; `PG_DSN`):
`hourly_equals_traces.error.sql`, `hourly_vs_daily.error.sql`, `trace_vs_gold.error.py` (cost = sum of leaves, no
duplicate spans), `unpriced_calls.error.sql` (the one unpriced check), `drill_priced.error.sql`,
`invoice_month.error.py`, `assistant_usage.error.py`, `event_time_range.error.sql` (event hour outside [2023-04-01,
landed_at + 1 h]), `eval_version_immutable.error.py`, `judge_fingerprint.error.sql` (results under an uncalibrated
fingerprint), `landing_orphans.warn.py`, `daily_stale.warn.sql`, `mixed_model_traces.warn.sql`,
`trace_too_long.warn.sql`. Span-level loss inside a flush is prevented by the `ops.stream_commit` check constraint.

## 12. Failure table (question 9)

| Failure | Inject | Expect | Check that proves it |
|---|---|---|---|
| Duplicate export | re-publish 50 stream messages with `rmq.Stream.publish_batch` | `mart.trace` rows, `revision` and cost unchanged; gold has 0 duplicates | `trace_vs_gold` passes; `select count(*), sum(cost_usd), max(revision) from mart.trace` equal before and after |
| Late child span | live agent holds its second `chat` span 10 min before export | trace closes at end + 3 min with one call (revision 1), recloses with both (revision 2); hour rebuilt | `mart.trace` row revision 2, cost = both calls priced from `usage.jsonl`; `late_spans` = 1 |
| Mid-month price change | section 9 steps 1-6 | before the 15th unchanged, from the 15th the drill rate; undo restores | per-day cost captures; `drill_priced` = 0 after undo; `invoice_month` passes |
| Judge swapped silently | change the judge model to Haiku 5.5, keep the version tag | first call's response model mismatches: exit 3, run blocked, no results written | `eval.run.status = 'blocked'`; `judge_fingerprint` passes |
| PII in prompts | replay 50 turns with synthetic emails and phone numbers | Collector masks the JSON-string content | `pii_leak_hits` = 0 on payloads and eval files; `lander_pii_hits` = 0; Collector summary attributes count the masks |
| Broken context propagation | assistant submits the tool without `copy_context` | tool spans start their own zero-call traces with `unknown` attribution | `orphan_span_rate` > 1%: page row in `ops.alert`; `mart.cost_hourly` unchanged by those traces |
| Lander crash mid-file | kill -9 during a write; then kill after rename, before commit | `.tmp` and orphan files ignored; spans landed again | `landing_orphans` lists the files; trace count and cost equal to a clean run |
| Modeler crash mid-upsert | kill inside the pass transaction | rollback; the next pass writes the same rows | `mart.trace` except `closed_at` equals a clean run both ways (`except all`); revision 1 |
| Postgres down | stop `ltw-postgres` 2 min during a replay | lander and modeler retry and retake their locks; stream holds the backlog | after restart: trace count = `turns_sent`, `stream_lag_s` back to 0 |
| RabbitMQ restart | restart `ltw-rabbitmq` during a replay | exporter retries; the replayer blocks on `force_flush` | trace count = `turns_sent`; `spans_dropped` printed (expected 0, S-2 one run: 40/40, 0 lost, 0 dup) |

## 13. Two costed alternatives for the core write path (question 10)

A (pick): lander files + periodic modeler over the files (sections 6, 7). B: the modeler consumes `otlp_spans` directly
(a second consumer) and keeps open traces in memory, writing marts on close; the lander still writes files for Spark
and payloads. All figures est (no prototype). 1x = one replay month at 1,000x + live; 10x = ten times the spans.

| Cost | A: files + periodic modeler | B: stream modeler with in-memory traces |
|---|---|---|
| RAM | lander buffer <= 64 MB; modeler window of 2-3 event hours of metadata < 50 MB | lander 64 MB + open traces + closed traces kept for lateness: < 100 MB at 1x, < 1 GB at 10x |
| Latency to mart | flush 30 s + pass 30 s + close_after | close_after + seconds |
| Bytes read per month | lander stream read 1.4 GB + metadata files about 3 times 0.3 GB = 1.7 GB (10x: 17 GB) | stream read twice, content included: 2.8 GB (10x: 28 GB) |
| Code size | lander 220 + modeler 260 + trace core 120 = 600 lines | lander 220 + stream modeler 300 + state checkpoint 120 + late path over files 100 + core 120 = 860 |
| Failure behaviour | pass = function of files; crash reruns it; no state to lose | crash loses state: restart from the oldest open trace's offset needs a checkpoint; a late span after eviction needs the files anyway |
| Dedup | one rule for modeler and Spark over the same files | a second dedup implementation over the stream |

Pick A: same freshness within the SLO, less code, one dedup rule, recovery by rerun (de-design rule 4); B reads about
1.6x the bytes. Reverse trigger: `trace_close_lag_p95_s` > 480 s with close_after 3 min, or `modeler_pass_s` p95 > 30 s
(both in section 11; S-6).

## 14. DDL (question 11)

Drafts in `sql/migrations/`, finished by the db-developer in M1.1: `0001_roles_schemas.sql` (schemas ref, mart, eval,
ops; roles `ltw_app` writer and `ltw_reader`), `0002_ops.sql`, `0003_ref.sql` (`ref.price` insert-only, function
`ref.model_prices(include_drill)` deriving half-open `valid` ranges with `lead()`, view `ref.model_price` =
`ref.model_prices(false)`), `0004_mart.sql` (`mart.trace.hour` is a stored generated column of `start_at` in UTC),
`0005_eval.sql`. Grants follow single writers: `ltw_app` has insert and select on `ref.price`, `ops.stream_commit`,
`mart.trace` (plus update), `eval.judge_version`, `eval.calibration`, and only `update (deleted_at)` on
`eval.dataset_version`; deletes only where a writer removes vanished groups (`mart.cost_hourly`, `mart.cost_daily`)
or expired payload rows (`ops.landing_file`). `ltw_reader` reads mart, ref, `ops.alert`, `ops.metric`,
`ops.dq_result` and eval except `eval.judgment.rationale`. Postgres stores no span row and no prompt or response text;
the judge rationale is the only free text and only `ltw_app` reads it. Rejected: a third payload role (no caller).
Measured results of the fix-round run: section 23.

## 15. Module layout and public functions (question 12)

Signatures only; bodies come in M1.x. Interchange types are frozen dataclasses. Classes only where there is state.

```python
# src/genai/__init__.py  (M1.3)
def setup(service: str, endpoint: str, id_source: str | None = None) -> TracerProvider: ...
def chat_span(model: str, provider: str, start_ns: int | None = None) -> ContextManager[Span]: ...
def record_usage(span: Span, uncached_input_tokens: int, output_tokens: int, *,
                 cache_read: int | None = None, cache_write: int | None = None,
                 source: str = "provider") -> None: ...
def record_content(span: Span, inputs: list[dict], outputs: list[dict],
                   system: list[dict] | None = None) -> None: ...   # sets JSON strings (D-015)
def submit_in_context(pool: ThreadPoolExecutor, fn: Callable, *args) -> Future: ...
def end_of_run(provider: TracerProvider, at_ns: int) -> SendStats: ...  # flush, marker, flush
# src/traffic/replay.py, usage.py  (M1.2, M1.3)
def turns(month: str, root: Path) -> Iterator[Turn]: ...       # sorted by (event time, turn_identifier)
def rebuild_usage(history: list[Message], reply: str) -> Usage: ...
def replay(turns: Iterable[Turn], speed: float, provider: TracerProvider) -> SendStats: ...
# src/assistant/agent.py  (M1.4)
def answer(prompt: str, prompt_version: str, client: Anthropic, log: Path) -> AgentResult: ...
# src/telemetry: rmq.py (copied), ledger.py (adapted), pii.py, otlp.py, landing.py, lander.py,
#                cost.py, trace.py, modeler.py, daily.py, monitor.py, __main__.py
class Stream: ...  # copied: declare, exists, consume, tail_offset, read_range, publish_batch, ack, close
def lock(dsn: str, consumer: str, stream: str, held: Connection | None = None) -> Connection | None: ...
def next_offset(conn: Connection, consumer: str, stream: str) -> int: ...
def insert_commit(conn, consumer, stream, first, last, *, counts: CommitCounts) -> bool: ...
def patterns(config: Path) -> list[re.Pattern]: ...
def scan(text: str, pats: list[re.Pattern]) -> tuple[str, int]: ...   # masked text, hits
def decode(body: bytes, offset: int) -> Decoded: ...          # Decoded(spans, payloads, counts)
def keep_payload(span: SpanRow) -> bool: ...
def write_files(spans: list[SpanRow], payloads: list[PayloadRow], roots: Roots,
                first: int, last: int) -> list[LandedFile]: ...
def expire_payloads(conn: Connection, roots: Roots, older_than: timedelta) -> int: ...
def run_lander(ctx: LanderContext, stream: Stream, conn: Connection) -> int: ...
def call_cost(usage: Usage, price: Price) -> Decimal | None: ...   # None = unpriced
def pick_price(prices: Sequence[Price], provider: str, model: str, at_ns: int,
               prompt_tokens: int) -> Price | None: ...
def build(spans: Sequence[SpanRow], prices: Sequence[Price]) -> TraceResult: ...  # trace + calls
def run_pass(conn: Connection, lake: Path, reprice: Interval | None = None) -> PassStats: ...
def daily_inputs(conn: Connection, day: date, source: str, lake: Path) -> Path: ...
def load_daily(conn: Connection, day: date, source: str, run: str, lake: Path) -> int: ...
def run_monitor(conn: Connection, stream: Stream, cfg: MonitorConfig) -> None: ...
# src/evals  (M1.10)
def sample(conn: Connection, payloads: Path, spec: SampleSpec) -> list[Item]: ...
def redact(items: list[Item], pats: list[re.Pattern]) -> list[Item]: ...
def dedup(items: list[Item], threshold: float = 0.8, num_perm: int = 128) -> list[Item]: ...
def freeze(conn: Connection, items: list[Item], dataset: str, root: Path) -> DatasetVersion: ...
def judge(item: Item, response: str, jv: JudgeVersion, client: Anthropic) -> Judgment: ...
def calibrate(conn: Connection, labels: Path, jv: JudgeVersion, client: Anthropic) -> CalibrationReport: ...
def gate(conn: Connection, version: DatasetVersion, base: str, cand: str, jv: JudgeVersion) -> GateResult: ...
# src/obskit (extended): checks.py adds orphan_rate, vs_baseline, band, lag, leak_hits; drops DLQ checks
# src/dqkit: runner.py copied as is (reads PG_DSN)
```

Other paths: `spark/daily.py`; `collector/config.yaml`; `dq/checks/*`; `sql/migrations/*`; `docker/`, `compose.yaml`
(services postgres, rabbitmq, streams, collector, lander, modeler, monitor; traffic and assistant on demand; spark and
grafana profiles, Grafana image `grafana/grafana-oss:12.3.1`); `tests/unit/{genai,traffic,telemetry,evals,obskit,
dqkit}`, `tests/integration`.

## 16. Reuse from data-contract-gate

| Piece | Verdict | Why |
|---|---|---|
| `wikistream/rmq.py` `Stream`, `Delivery` | copy as is | proven consume with `x-stream-offset` (S-5), confirms and reconnects; the drill reuses `publish_batch` |
| `wikistream/ledger.py` lock, next_offset, insert_commit | adapt: drop `heartbeat`; `insert_commit` takes span counts | the fence is the same; span accounting needs four more columns |
| `landing.py` `write_files`, `LandedFile` | adapt | same `.tmp` + rename and offsets in names; its wiki column and path are hard-coded; adds kind, source, `wm_end_ns`, `eor_ns` |
| `lander.py` loop and `commit` | adapt | same flush and fenced commit; OTLP decode, payload split, flush before exit 2 |
| `hourly.py` rebuild of touched hours with advisory lock | adapt into `modeler.py` | the unit becomes the trace; the hour table is rebuilt from `mart.trace` |
| `daily_load.py` + `spark/daily.py` input-set pattern | adapt | same file list and run directory per input set, keyed by files and prices |
| `obskit` (`checks.py`, `sink.py`) | copy, drop `violation_rate`, `dlq_age`, `dlq_depth`, extend | alert path and Result type fit; no DLQ here |
| `dqkit` runner and `DQ_CHECKS_DIR` | copy as is | reads `PG_DSN`; this project uses `PG_DSN` too (interfaces section 15) |
| `ops.stream_commit`, `ops.alert`, `ops.metric`, `ops.dq_result`, `ops.job_watermark` DDL | copy; `stream_commit` gains span counts | same shape |
| validator, schemas, rules, wire, replay, reconcile, halt, translate, sunset, producer | drop | no Avro contract, no DLQ, no v2 migration: the Collector is the only producer |

## 17. Mart contract (model-contract template)

`mart.trace`: one row per closed trace, key trace_id, overwritten to latest state (late spans and repricing restate in
place, `revision` counts restatements). Source grain: spans dedup on (trace_id, span_id) (`trace_vs_gold`). Keys:
trace_id is the producer's id (deterministic for the replay). Missing attribution: `unknown` sentinels, counted in
`orphan_spans`, never rejected. History: none in the mart; prices are insert-only versions turned into half-open
`[valid_from, next valid_from)` ranges, open end null (infinity); the first version starts at the model's launch
date (OpenAI, cited) or at the 2026-12-14 observation date (Claude); earlier calls are unpriced and counted. Business
zone: UTC; hour and day derived from the trace start (min span start). Currency: USD for every price (all sources).

| Measure | Type and unit | Currency | Additivity | Rounding |
|---|---|---|---|---|
| `cost_usd` | numeric(20,12) | USD | additive | none in storage; 2 decimals on display |
| `input_tokens`, `output_tokens`, `cache_read_tokens`, `cache_write_tokens` | bigint tokens | n/a | additive | exact |
| `n_spans`, `n_calls`, `orphan_spans`, `unpriced_calls` | int | n/a | additive | exact |
| `max_call_output_tokens`, `depth` | int | n/a | non-additive | exact |

| Promise | Value |
|---|---|
| Closed-period rule | no external filer reads closed totals: restated in place, `revision` + 1 (de-design rule 7 flip) |
| As-reported query | the reconciliation evidence file `docs/evidence/invoice-2024-02.json` written at the close |
| As-of query | `select model, sum(cost_usd) from mart.cost_daily where source = 'traffic' and day >= '2024-02-01' and day < '2024-03-01' group by model` |
| Restatement window | 400 days (span file retention) |
| Open questions | none from a consumer yet; Grafana owner confirms the UTC day in M1.11 |
| Who is told | `ops.metric` `restated_traces` per pass |
| Reconciliation source | M3.2 invoice per model per month; assistant usage log per response |
| On a failed check | fail closed for the invoice claim (no number in README); marts stay readable |
| Irreversible sinks | none |
| Sunset | none |

Evidence: unrun (no data loaded yet). M1.6 runs `fact_grain` on `mart.trace` and both contract queries.

## 18. Governance

Classification (governance rule 1): `gen_ai.input.messages`, `gen_ai.output.messages`, `gen_ai.system_instructions`,
`gen_ai.tool.call.*` = personal (free text, carried as JSON strings, D-015); `gen_ai.conversation.id` = pseudonymous
(personal for the replay); `app.tenant` (country), `app.language` = none (coarse); `eval.judgment.rationale` =
personal. `mart.trace.conversation_id` is pseudonymous and read by `ltw_reader`: accepted because the replay's value is
the public dataset's hash and the live value is a random id we mint (no link to a person). One PII policy: the
Collector redaction processor; the lander scan and the monitor leak scan only detect what it missed.

| Store | Holds personal | Retention | Erasure path | Owner |
|---|---|---|---|---|
| stream `otlp_spans` | redacted content | 7 d | expiry | lander |
| payload store | redacted content | 21 d by landed_at | expiry (lander deletes, monitor alerts) | lander |
| span metadata files | conversation id | 400 d | none needed (pseudonymous, public source) | lander |
| eval dataset files | redacted prompts and responses | 180 d | delete the version directory, set `deleted_at` | evals |
| `eval.judgment.rationale` | possible quotes | 180 d | `update ... set rationale = null` (column grant) | evals |
| Postgres backups | none planned | n/a | n/a | lead |

Personal data here is public dataset text (ODC-BY) and synthetic drill values; no end user exists. Erasure by expiry
within 30 days (governance rule 3); a per-subject erasure ledger is not built (reverse trigger: a real end user).

## 19. One-way doors and ADRs

D-003 write path A; D-004 span tree and deterministic replay ids; D-005 content and payload split (amended by D-015:
JSON strings); D-006 `input_tokens` includes cache tokens; D-007 per-source event-time watermark, close_after 3 min,
end-of-run marker; D-008 grain of `mart.trace` and the cost marts (trace start hour, `mixed`/`unknown`, n_calls > 0);
D-009 insert-only price versions with derived ranges, explicit reprice, scoped drill; D-010 binary rubric and gate
rule; D-011 lander dedup scope and no DLQ; D-012 tenant and feature mapping. All proposed; council for D-004, D-006,
D-008 if the reviewer contests.

## 20. Assumptions to confirm

- A-1 confirmed (S-5): each delivery carries `x-stream-offset` as an int.
- A-2 confirmed (S-2): the rabbitmq exporter publishes to the pre-declared stream through the default exchange.
- A-3 refuted (S-1): redaction does not mask nested values; replaced by D-015.
- A-4 confirmed (S-5): a custom `IdGenerator` works. The structured-attribute half is moot under D-015.
- A-5 The exporter's body is a serialized `ExportTraceServiceRequest` (col-8 wording; S-2 decoded it, confirm in M1.5).
- A-6 WildChat sent no system prompt; A-7 no cached tokens in Feb 2024; A-8 the assistant uses only 5-minute cache.
- A-9 gpt-3.5-turbo-0125 price starts 2024-01-25 (post date, oa-6); any later launch before 2024-02-16 changes no
  priced call.
- A-10 Claude price rows start at the 2026-12-14 observation date; the live run happens after it.
- A-11 Anthropic usage `input_tokens` excludes cache tokens (cl-1 formula), so D-006's sum is right.
- A-12 The management API exposes an unroutable-message counter (S-7).

## 21. Spikes

| Spike | Measures | Pass | Unit / result |
|---|---|---|---|
| S-1 | redaction on structured `gen_ai.input.messages` | masked inside a part | M1.1: FAILED (exit 1) -> D-015 |
| S-2 | exporter to a pre-declared stream; broker restart; `queue_batch` status | message lands; no loss | M1.1: PASS, 40/40, 0 lost, 0 dup (one run); `batch` kept |
| S-3 | broker max message size; largest real 128-span batch | largest < limit / 2 | M1.1: 16,777,216 B limit, 7.08 MB worst: PASS |
| S-4 | lander throughput on one replayed day | >= 1,000 spans/s (target, unverified) | M1.5 |
| S-5 | custom IdGenerator; `x-stream-offset` header | ids equal the formula; offset is an int | M1.1: PASS |
| S-6 | live trace close lag and modeler pass time | p95 close lag < 600 s, pass p95 < 30 s | M1.6 |
| S-7 | management API unroutable counter name and that a publish to a missing queue moves it | counter moves | M1.8 |
| S-8 | kappa per item on `hs2-val-300-s1` | >= 0.7 (target, unverified) | M1.10 |
| S-9 | gate runtime and cost on 1,000 items | < 20 min, < $15 | M1.10 |
| S-10 | p95 of the Grafana cost and trace panels on a replayed month | < 2 s | M1.11 |

## 22. First slice and acceptance

Slice: 3 real February turns (turn_identifier 2317246 and 2317249 of one gpt-3.5-turbo-0125 conversation, plus one
gpt-4-1106-preview turn) and the end-of-run marker -> `traffic` -> Collector -> `otlp_spans` -> lander -> span and
payload files -> modeler -> `mart.trace`, `mart.cost_hourly`.
Acceptance: `select count(*) from mart.trace` = 3 (the marker makes the source idle, so all three close); the row for
trace `16c294c99e6b7e563b9fd41a2ed5df70` has input_tokens 105, output_tokens 46, cost_usd 0.000121500000 (105 x $0.50 +
46 x $1.50 per 1M, derived by hand); publishing the same messages again leaves every row and `revision` unchanged;
`mart.cost_hourly` for hour 2024-02-17 05:00Z equals the group-by of `mart.trace` where n_calls > 0.

## 23. Review response (fix round 1, run 2026-12-14-M0.3-fix1)

Reviews: `ledger/reviews/M0.3-design-opus.md` (O), `ledger/reviews/M0.3-design-neon.md` (N); lead spike decisions
(L) from `docs/evidence/M1.1/`.

| Id | Change | Where |
|---|---|---|
| O1 = N4 | zero-call and orphan traces get `unknown` / null sentinels and are counted, never rejected; cost marts hold only n_calls > 0 and group by the trace model on both sides; gold carries trace attribution | 7 step 4 and 7; 8; 12 row 6; 0004 |
| O2 | `ref.price` insert-only (`ltw_app` insert, select); corrections are new rows; reprice is an explicit command over a time range | 7 Prices; 14; 0003 |
| O3 | drill rows flagged `drill`, read only via `ref.model_prices(true)` by one reprice command; documented undo; `drill_priced` check; invoice reads the default | 9; 11; 12 row 3; 0003, 0004 |
| N1 | end-of-run marker; idle source (`E_s >= W_s`) closes every trace and completes every hour; same-day `make daily` | 3; 6 Commit; 7; 0002 `eor_ns` |
| N2 | lander commits buffered messages before exit 2; `--skip-offset N` requires `N == next_offset` | 6 Undecodable; 6 crash table |
| N3 | v1 reuse needs judge fingerprint and `done`; band per fingerprint over `done` runs; gate fails closed with no gated item | 10 gate; 11 table |
| N5 | reprice by `[start_at, end_at]` overlap, any model; daily run keyed by files and price hash; `daily_stale` compares both | 7 Prices; 8 |
| N6 | replayer blocks on `force_flush`, counts SDK drops and export failures, end-to-end check prints them; S-2 result | 3 Replay pacing; 12 row 10 |
| N7 | `open_from` per source keeps any open trace in the window; step 2 reads hour - 1 h to hour + 1 h; touched hours = previous and new hour | 7 steps 1, 2, 7; ops.job_watermark keys |
| O4 | `mart.trace.hour` is a stored generated column from `start_at` in UTC | 0004 |
| O5 | grants per single writer: no delete on commits, traces, eval history; `update (deleted_at)` only; reader reads `ops.alert`, `ops.metric`, `ops.dq_result` | 14; 0002, 0004, 0005 |
| O6 | interfaces: attribute parse rules, `attrs_json` encoding, no old names, 6-field stratum, `items.parquet` types and a sample row, `file_id` in daily inputs | interfaces 4, 10, 13 |
| O7 | A bytes include the lander read (1.7 GB vs 2.8 GB); `modeler_pass_s` metric; `closed_at` set once | 13; 11; 7 |
| O8 | cut `ltw_payload`, `currency`, 1h write rate, old semconv names, obskit DLQ checks; payload share stated once (35%, 460 MB) | 1; 3; 4; 14; 16; 0001, 0003 |
| O9 | `ledger.py` adapted (drop heartbeat, span counts); `landing.py` adapt noted; dqkit as is with `PG_DSN` | 16; interfaces 15 |
| O10 | done by the lead (D-013/D-014 renumbered) | ledger |
| N8 | span accounting per commit with a table check; conflicts counted in the modeler; flush-only conflict metric dropped | 6; 7 step 3; 0002 |
| N9 | turns sorted by event time; `price_ranges` dropped (ranges cannot overlap or gap by construction); null usage = 0 tokens counted; null rate with tokens = unpriced | 3; 7 steps 5, 6; 11 |
| N10 | cut client attributes, Prometheus scrape (unroutable counter via management API instead), monitor deletes, `cost_hourly.final` / `revision`, `restated_final_hours`, heartbeats, duplicate unpriced check, `price_seen` polling | 3; 4; 5; 7; 11; 0004 |
| L1 (S-1) | content as JSON strings (D-015), semconv deviation recorded; lander `json.loads`; Collector is the one policy | 3; 4; 18; interfaces 2, 5 |
| L2 (S-2) | `batch` kept; RabbitMQ restart result in the failure table | 5; 12 |
| L3 (S-3) | 128-span batches, 16,777,216 B limit, 7.08 MB worst case; content cap removed | 5 |
| L4 (S-5) | A-1 and A-4 confirmed | 20, 21 |
| L5 | Grafana `grafana/grafana-oss:12.3.1`; Collector credentials from `RABBITMQ_DEFAULT_USER` / `PASS` | 5; 15 |

Fix-round DDL run, measured 2026-12-14 on `postgres:17.12` (`ltw-arch-pg`, run twice, stopped by name, exit 0): the
five migrations apply with `ON_ERROR_STOP=1`, exit 0 each; base tables ref 1, mart 3, eval 5, ops 6. Probes:
`ref.model_prices(false)` gives 10.000000 on 2024-02-20 with a drill row present; `ref.model_prices(true)` gives 10 at
2024-02-14 23:59:59Z and 9 at 2024-02-15 00:00Z; a correction row (same valid_from, rate 11) wins with price_id 3. As
`ltw_app`: `update` and `delete` on `ref.price`, `delete` on `mart.trace` and `ops.stream_commit`, and `update` of
`eval.dataset_version.sha256` are denied; `update (deleted_at)` works. A zero-call trace with `unknown` sentinels
inserts; its generated hour is 2026-12-15 10:00 UTC from a 10:59:58Z start read in an Asia/Kolkata session. A commit
row with 500 decoded and 490 + 5 + 4 is rejected by the span check; 490 + 6 + 4 inserts. As `ltw_reader`:
`ops.alert` and `ref.model_price` read; `eval.judgment.rationale` and `ops.landing_file` are denied.
