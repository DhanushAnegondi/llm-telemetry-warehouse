# Interfaces

Pinned formats, one sample each (L-102). Design and reasons: [design.md](design.md). Values in samples come from the
real WildChat-1M turn with turn_identifier 2317249 (gpt-3.5-turbo-0125, 2024-02-17 05:43:11Z, country Russia),
measured on 2026-12-14; token counts by tiktoken cl100k_base with the cookbook count; ids by the formulas in section 1.
A value marked `<live>` exists only after a live run; it is shown as a shape, not a number. Fix round 1 changes:
design section 23.

## 1. Ids

| Id | Rule | Sample |
|---|---|---|
| replay trace_id | sha256(`wildchat-1m:` + turn_identifier)[:16] | `16c294c99e6b7e563b9fd41a2ed5df70` |
| replay span_id | sha256(trace_id bytes + stem)[:8], stem `chat_turn` or `chat` | root `9032e7b42f3a8aaa`, chat `64aa0e73d3b809a5` |
| payload keep bucket | int(sha256(trace_id bytes)[:8], big-endian) mod 100; kept by rule 6 when < 20 | `30` (not kept by rule 6) |
| live ids | SDK random | `<live>` |
| eval item_id | trace_id hex | `16c294c99e6b7e563b9fd41a2ed5df70` |

## 2. Span (OTLP, as the lander decodes it), replayed chat leaf

Resource: `service.name = traffic`, `app.replay_run = r-2024-02-a`. Scope: name `ltw.genai`, schema_url
`https://opentelemetry.io/schemas/semconv-genai-dev/0.1.0-dev`.

```json
{
  "trace_id": "16c294c99e6b7e563b9fd41a2ed5df70",
  "span_id": "64aa0e73d3b809a5",
  "parent_span_id": "9032e7b42f3a8aaa",
  "name": "chat gpt-3.5-turbo-0125",
  "kind": "SPAN_KIND_CLIENT",
  "start_time_unix_nano": 1708148591000000000,
  "end_time_unix_nano": 1708148591000000000,
  "status": {"code": "STATUS_CODE_UNSET"},
  "attributes": {
    "gen_ai.operation.name": "chat",
    "gen_ai.provider.name": "openai",
    "gen_ai.request.model": "gpt-3.5-turbo-0125",
    "gen_ai.response.model": "gpt-3.5-turbo-0125",
    "gen_ai.usage.input_tokens": 105,
    "gen_ai.usage.output_tokens": 46,
    "gen_ai.conversation.id": "<conversation_hash of the row>",
    "app.feature": "wildchat-gpt35",
    "app.tenant": "Russia",
    "app.prompt_version": "wildchat-unknown",
    "app.turn_index": 2,
    "app.language": "English",
    "app.toxic": false,
    "app.redacted": false,
    "app.usage_source": "rebuilt:tiktoken-cl100k_base:cookbook",
    "gen_ai.input.messages": "[{\"role\":\"user\",\"parts\":[{\"type\":\"text\",\"content\":\"(A\\u2208=Letters bonding to), my modelled chemical formula is (A\\u2208)-CH-CH-CH-CH-CH-CH-(A\\u2208), name: benzene\"}]},{\"role\":\"assistant\",\"parts\":[{\"type\":\"text\",\"content\":\"Correct! The chemical formula for benzene is C6H6, with alternate double bonds between carbon atoms. Each carbon atom is bonded to one hydrogen atom.\"}]},{\"role\":\"user\",\"parts\":[{\"type\":\"text\",\"content\":\"Give my-modelled chemical formula for phenyl tetra-thio-tetrahedranide\"}]}]",
    "gen_ai.output.messages": "[{\"role\":\"assistant\",\"parts\":[{\"type\":\"text\",\"content\":\"The chemical formula for phenyl tetra-thio-tetrahedranide would be (Ph\\u2208)-S-S-S-S-(Ph\\u2208), where Ph stands for the phenyl group (C6H5).\"}]}]"
  }
}
```

Content attributes are `string_value` holding compact JSON of the genai-14 message shape (D-015; recorded deviation
from semconv-genai v0.1.0, which asks for structured AnyValue). The Collector redaction processor masks inside these
strings. The `conversation_hash` value is left out of this file on purpose: M1.2 prints it in its evidence. Root span
`chat_turn` (SERVER) carries the same `app.*` attributes and no `gen_ai.usage.*` or content.

Live agent (shape): root `invoke_agent ltw-assistant` with `gen_ai.agent.name = ltw-assistant`,
`gen_ai.conversation.id = <uuid4 we mint>`; leaves `chat claude-haiku-5-5` with `gen_ai.response.id`,
`gen_ai.response.finish_reasons`, `gen_ai.usage.input_tokens` = input + cache_read + cache_write (D-006),
`gen_ai.usage.cache_read.input_tokens`, `gen_ai.usage.cache_write.input_tokens`, `app.usage_source = provider`;
`execute_tool {name}` with `gen_ai.tool.name`, `gen_ai.tool.call.id`, `gen_ai.tool.type = function`. A chat call that
failed before a response has status ERROR and no usage attributes.

End-of-run marker: name `ltw.end_of_run`, kind INTERNAL, no parent, no attributes besides resource; start = end = the
producer's clock at the end of its run, sent after `force_flush()` and flushed again.

## 3. Stream message

Stream `otlp_spans` (`x-queue-type=stream`, `x-max-age=7D`, `x-max-length-bytes=20000000000`), declared by `python -m
telemetry declare` before the Collector starts. Publisher: Collector rabbitmq exporter, default exchange, routing key
`otlp_spans`, persistent, OTLP protobuf, batches of at most 128 spans (worst real case 7.08 MB against the broker's
16,777,216-byte limit, S-3). Body: serialized `opentelemetry.proto.collector.trace.v1.ExportTraceServiceRequest`.
Delivered header used by the lander: `x-stream-offset` (int, S-5). Sample delivery as `rmq.Delivery`:

```python
Delivery(offset=4182, body=b"\n\xa3\x0e\n...", headers={}, tag=17)
```

(offset and tag illustrate the shape; `x-stream-offset` is popped into `offset` by the copied `Stream._next`).

## 4. Landing spans Parquet (`$LAKE/spans/...`)

Path sample: `spans/source=traffic/event_date=2024-02-17/hour=05/otlp_spans-000000000004180-000000000004190.parquet`.
Compression zstd.

Parse rules (lander, `telemetry.otlp.decode`):

- Each typed column reads one attribute and one AnyValue branch, given in the table. A value in another branch leaves
  the column null and adds 1 to `attr_type_errors`; the span still lands.
- Only the names in the table are read (both producers are ours; older semconv names are not mapped).
- Content keys (`gen_ai.input.messages`, `gen_ai.output.messages`, `gen_ai.system_instructions`,
  `gen_ai.tool.call.arguments`, `gen_ai.tool.call.result`) never enter this file; they go to section 5.
- Every other attribute goes to `attrs_json`: an object with keys sorted; `string_value` -> JSON string, `bool_value`
  -> true/false, `int_value` -> JSON integer, `double_value` -> JSON number, `array_value` -> JSON array of converted
  values, `kvlist_value` -> JSON object, `bytes_value` -> base64 string. Compact separators, UTF-8, no escaping of
  non-ASCII (`ensure_ascii=False`).

| Column | Type | Attribute / field (AnyValue branch) | Sample |
|---|---|---|---|
| stream_offset | int64 | delivery `x-stream-offset` | 4182 |
| trace_id | binary(16) | span | 16c294c99e6b7e563b9fd41a2ed5df70 |
| span_id | binary(8) | span | 64aa0e73d3b809a5 |
| parent_span_id | binary(8) null | span (empty = null) | 9032e7b42f3a8aaa |
| name | string | span | chat gpt-3.5-turbo-0125 |
| kind | int8 | span | 3 |
| start_ns, end_ns | int64 | span | 1708148591000000000, 1708148591000000000 |
| status_code | int8 | span | 0 |
| source | string | resource `service.name` (string) | traffic |
| replay_run | string null | resource `app.replay_run` (string) | r-2024-02-a |
| schema_url | string | `ScopeSpans.schema_url` | https://opentelemetry.io/schemas/semconv-genai-dev/0.1.0-dev |
| operation | string null | `gen_ai.operation.name` (string) | chat |
| provider | string null | `gen_ai.provider.name` (string) | openai |
| request_model, response_model | string null | `gen_ai.request.model`, `gen_ai.response.model` (string) | gpt-3.5-turbo-0125, gpt-3.5-turbo-0125 |
| response_id | string null | `gen_ai.response.id` (string) | null |
| input_tokens, output_tokens | int64 null | `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens` (int) | 105, 46 |
| cache_read_tokens, cache_write_tokens | int64 null | `gen_ai.usage.cache_read.input_tokens`, `gen_ai.usage.cache_write.input_tokens` or the deprecated `gen_ai.usage.cache_creation.input_tokens` (int; `cache_write` wins) | null, null |
| conversation_id | string null | `gen_ai.conversation.id` (string) | `<conversation_hash>` |
| feature, tenant, prompt_version | string null | `app.feature`, `app.tenant`, `app.prompt_version` (string) | wildchat-gpt35, Russia, wildchat-unknown |
| turn_index | int32 null | `app.turn_index` (int) | 2 |
| language | string null | `app.language` (string) | English |
| toxic, redacted | bool null | `app.toxic`, `app.redacted` (bool) | false, false |
| usage_source | string null | `app.usage_source` (string) | rebuilt:tiktoken-cl100k_base:cookbook |
| payload_kept | bool | `keep_payload` result | false |
| content_bytes | int64 | sum of UTF-8 bytes of the text parts of the content attributes | 460 |
| attrs_json | string | every other attribute | {} |

`content_bytes` sample: 105 + 149 + 70 + 136 = 460 (99, 149, 70 and 132 characters; each of the five `∈` is 3
bytes).

## 5. Payload Parquet (`$PAYLOADS/payloads/...`, restricted)

| Column | Type | Sample |
|---|---|---|
| stream_offset | int64 | 4182 |
| trace_id, span_id | binary | as above |
| source | string | traffic |
| attr | string | gen_ai.output.messages |
| content_json | string | `[{"role":"assistant","parts":[{"type":"text","content":"The chemical formula ..."}]}]` |
| pii_hits | int32 | 0 |

One row per content attribute per span occurrence. `content_json` is the attribute string after `json.loads` and
`json.dumps(..., ensure_ascii=False, separators=(",", ":"))`, with any pattern hit masked to `****` (`pii_hits` counts
them; a non-zero value is a Collector miss). A value that is not valid JSON is stored as a JSON string literal and
counted as `content_not_json`. Written only when `keep_payload` is true (the sample trace has bucket 30, English, turn
2, 46 output tokens: not kept; the row shows the shape a kept span gets).

## 6. `ops.landing_file` row

```
file_id 912 | kind spans | source traffic | stream otlp_spans | first_offset 4180 | last_offset 4190
event_hour 2024-02-17 05:00:00+00 | path spans/source=traffic/event_date=2024-02-17/hour=05/otlp_spans-...
rows 214 | bytes 41873 | wm_end_ns 1708150310000000000 | eor_ns null | landed_at <wall clock>
```

(file_id, offsets, rows and bytes show the shape; wm_end_ns is a 2024-02-17 05:xx instant; `eor_ns` is set only on a
file holding an `ltw.end_of_run` span).

## 7. Prices: `ref.price` rows (seed, M1.2 loads all with sources) and `ref.model_prices(include_drill)`

| provider | model | min_prompt_tokens | valid_from | input | output | cache_read | cache_write | batch_factor | drill | source_card |
|---|---|---|---|---|---|---|---|---|---|---|
| openai | gpt-4-1106-preview | 0 | 2023-11-06 | 10.000000 | 30.000000 | null | null | null | false | oa-5 |
| openai | gpt-3.5-turbo-0613 | 0 | 2023-06-13 | 1.500000 | 2.000000 | null | null | null | false | oa-3 |
| openai | gpt-3.5-turbo-0125 | 0 | 2024-01-25 | 0.500000 | 1.500000 | null | null | null | false | oa-6 |
| anthropic | claude-haiku-5-5 | 0 | 2026-12-14 | 0.100000 | 0.500000 | 0.010000 | 0.125000 | 0.500 | false | cl-4, cl-5 |
| anthropic | claude-haiku-5-5 | 100001 | 2026-12-14 | 0.500000 | 2.500000 | 0.050000 | 0.625000 | 0.500 | false | cl-4, cl-5 |
| anthropic | claude-sonnet-5-5 | 0 | 2026-12-14 | 2.000000 | 10.000000 | 0.100000 | 2.500000 | 0.500 | false | cl-4, cl-5 |

USD per 1M tokens (OpenAI per-1K card prices x 1,000); `cache_write` is the 5-minute write rate. Claude `valid_from`
is the 2026-12-14 observation date, not an effective date (A-10). gpt-3.5-turbo-0125 starts at the post date (A-9).
The Sonnet row prices the judge for the eval cost guard; judge calls are not telemetry. Rows are insert-only. The
function returns, per (provider, model, min_prompt_tokens), the newest price_id per valid_from with `valid =
[valid_from, next valid_from)`; `include_drill = false` everywhere except the drill's reprice command. Sample output
row: `price_id 3 | openai | gpt-3.5-turbo-0125 | 0 | ["2024-01-25 00:00:00+00",) | 0.500000 | 1.500000 | null | null |
null | false` (price_id illustrates the shape).

Cost of one call, `telemetry.cost.call_cost`: `((input - cache_read - cache_write) * input_rate + cache_read *
cache_read_rate + cache_write * cache_write_rate + output * output_rate) / 1_000_000`, `Decimal`; a 0-token term is 0
even with a null rate; tokens with a null rate return `None` (unpriced). Sample: 105 x 0.5 / 1e6 + 46 x 1.5 / 1e6 =
0.0001215 USD.

## 8. `mart.trace` row (sample trace)

```
trace_id \x16c294c99e6b7e563b9fd41a2ed5df70 | source traffic | start_at 2024-02-17 05:43:11+00
end_at 2024-02-17 05:43:11+00 | hour 2024-02-17 05:00+00 (generated) | root_name chat_turn
feature wildchat-gpt35 | tenant Russia | prompt_version wildchat-unknown | turn_index 2 | language English
toxic f | redacted f | provider openai | model gpt-3.5-turbo-0125
n_spans 2 | n_calls 1 | n_tools 0 | n_errors 0 | orphan_spans 0 | depth 2
input_tokens 105 | output_tokens 46 | cache_read_tokens 0 | cache_write_tokens 0 | max_call_output_tokens 46
cost_usd 0.000121500000 | unpriced_calls 0 | drill_priced f | usage_source rebuilt:tiktoken-cl100k_base:cookbook
payload_kept f | revision 1
```

Sentinel row shape (broken-propagation drill, a tool span alone): `root_name execute_tool {tool_name}` (not an
entry span), `feature unknown | tenant unknown | prompt_version unknown | provider unknown | model unknown | n_spans 1 |
n_calls 0 | orphan_spans 1 | cost_usd 0 | usage_source none`. Such rows stay out of `mart.cost_hourly` and
`mart.cost_daily` (both hold n_calls > 0 only), which are the group-by of these columns on their keys
(`0004_mart.sql`).

## 9. Gold `llm_calls` Parquet

Path: `$LAKE/gold/llm_calls/source=traffic/day=2024-02-17/run-<N>-<P>/part-00000-*.parquet`. One row per priced call,
attribution taken from its trace (the same `telemetry.trace.build` as the modeler):

| Column | Type | Sample |
|---|---|---|
| trace_id, span_id | binary | 16c294c99e6b7e563b9fd41a2ed5df70, 64aa0e73d3b809a5 |
| source | string | traffic |
| day | date | 2024-02-17 |
| hour | timestamp (UTC) | 2024-02-17 05:00 (trace start hour) |
| call_start, trace_start | timestamp (UTC) | 2024-02-17 05:43:11, 2024-02-17 05:43:11 |
| provider, request_model, response_model | string | openai, gpt-3.5-turbo-0125, gpt-3.5-turbo-0125 |
| trace_model | string | gpt-3.5-turbo-0125 (`mixed` or the model) |
| feature, tenant, prompt_version | string | wildchat-gpt35, Russia, wildchat-unknown |
| turn_index | int | 2 |
| language | string | English |
| input_tokens, output_tokens, cache_read_tokens, cache_write_tokens | bigint | 105, 46, 0, 0 |
| price_id | bigint | price_id of the 0125 row |
| cost_usd | decimal(38,12) | 0.000121500000 |
| usage_source | string | rebuilt:tiktoken-cl100k_base:cookbook |

`mart.cost_daily` groups gold by (day, source, feature, tenant, prompt_version, trace_model).

## 10. Daily inputs file

`$LAKE/_daily/source=traffic/day=2024-02-17/inputs-912-3f9a1c0b7e42.json` (N and P show the shape):

```json
{"day": "2024-02-17", "source": "traffic", "max_file_id": 912, "price_hash": "3f9a1c0b7e42",
 "files": [{"file_id": 880, "path": "spans/source=traffic/event_date=2024-02-16/hour=23/otlp_spans-...parquet"},
           {"file_id": 912, "path": "spans/source=traffic/event_date=2024-02-17/hour=05/otlp_spans-...parquet"}],
 "prices": [{"price_id": 3, "provider": "openai", "model": "gpt-3.5-turbo-0125", "min_prompt_tokens": 0,
             "valid_from": "2024-01-25T00:00:00Z", "valid_to": null, "input_per_mtok": "0.500000",
             "output_per_mtok": "1.500000", "cache_read_per_mtok": null, "cache_write_per_mtok": null}]}
```

Each `files` entry also carries `rows` (span rows in that file, from `ops.landing_file`); Spark fails when the rows
it read differ from their sum. Decimals travel as strings. `price_hash` = first 12 hex of sha256 of the `prices` array serialized with sorted keys.

## 11. Assistant usage log (`$DATA/assistant/usage.jsonl`), one line per API response

```json
{"response_id": "<live>", "model": "claude-haiku-5-5", "trace_id": "<live hex>", "span_id": "<live hex>",
 "started_at": "<live>", "ended_at": "<live>",
 "usage": {"input_tokens": "<live>", "output_tokens": "<live>", "cache_read_input_tokens": "<live>",
           "cache_creation_input_tokens": "<live>",
           "cache_creation": {"ephemeral_5m_input_tokens": "<live>", "ephemeral_1h_input_tokens": 0}}}
```

`usage` is the API block copied unchanged (cl-1); `ephemeral_1h_input_tokens` must be 0 (A-8).

## 12. Invoice file (oracle, M3.2)

`data/invoice/openai-2024-02.csv`, header and one row shape:

```
provider,model,calls,input_tokens,output_tokens,cached_input_tokens,cost_usd,price_source
openai,gpt-3.5-turbo-0125,15161,<oracle>,<oracle>,0,<oracle>,oa-6
```

Calls per model are measured (15,161 for 0125 in February event time); token and cost columns are the oracle's own.

## 13. Eval files

`$EVALS/datasets/wildchat-en/v1/items.parquet`:

| Column | Type | Sample |
|---|---|---|
| item_id | string | 16c294c99e6b7e563b9fd41a2ed5df70 |
| trace_id | binary(16) | 16c294c99e6b7e563b9fd41a2ed5df70 |
| stratum | string (6 fields, `|`-joined: feature, model, turn bucket, output, redacted, status) | `wildchat-gpt35|gpt-3.5-turbo-0125|turn2-3|short|plain|ok` |
| feature, model, language | string | wildchat-gpt35, gpt-3.5-turbo-0125, English |
| turn_index | int32 | 2 |
| messages_json | string | redacted input messages, the section 5 shape |
| reference_output_json | string | redacted output, for reading only |
| minhash_cluster | int32 | 0 |

The sample row is the shape the sample trace would have if its payload were kept (it is not: section 5).
`manifest.json`:

```json
{"dataset": "wildchat-en", "version": 1, "n_items": 1000, "sha256": "<64 hex of items.parquet>",
 "sampler": {"seed": "wildchat-en:1", "floor": 10, "strata": ["feature", "model", "turn_bucket", "long_output",
             "redacted", "error"], "minhash": {"num_perm": 128, "threshold": 0.8, "shingle": "word3|char5"}},
 "source_window": ["2024-02-01T00:00:00Z", "2024-03-01T00:00:00Z"], "parent_version": null}
```

Judge output (structured, one per item and response):

```json
{"answers_request": true, "correct": true, "coherent": true, "rationale": "<judge text, restricted column>"}
```

Calibration report row = `eval.calibration` columns. Gate result (`docs/evidence/gate-<run>.json`):

```json
{"dataset": "wildchat-en", "version": 1, "baseline": "assistant-v1", "candidate": "assistant-v2",
 "judge_fingerprint": "<64 hex>", "baseline_run": "<uuid, reused only on equal V, prompt, model, fingerprint, done>",
 "candidate_run": "<uuid>", "n_items": "<items judged in both runs>", "label_set": "hs2-val-300-s2",
 "items": {"answers_request": {"kappa": "<run>", "gated": true, "delta": "<run>", "ci": ["<run>", "<run>"]}},
 "verdict": "fail|pass", "rule": "fail if a gated item has ci_high < 0 and delta <= -0.03, or no item is gated",
 "cost_usd": "<run>"}
```

## 14. Commands and exit codes

| Command | Does | Exit |
|---|---|---|
| `python -m telemetry declare` | declares `otlp_spans` (idempotent); compose runs it before the Collector | 0 ok, 1 broker error |
| `python -m telemetry lander` | loop; also expires payload files older than 21 d once an hour | 0 stop (an undecodable message is skipped: ledger n_dlq 1, page alert `undecodable`), 2 refused `--skip-offset`, 4 lock or fence lost |
| `python -m telemetry lander --skip-offset N` | commits offset N alone with n_dlq = 1 | 0, 2 when N != next_offset |
| `python -m telemetry modeler [--once]` | loop or one pass | 0, 4 lock |
| `python -m telemetry modeler --reprice --from T1 --to T2` | restates traces overlapping [T1, T2) at current prices; `LTW_PRICE_DRILL=1` includes drill rows (drill only) | 0, 4 lock |
| `python -m telemetry daily-inputs --day D --source S` | writes the inputs file, prints its path | 0, 2 day not complete |
| `spark-submit spark/daily.py --inputs PATH` | gold `llm_calls` | Spark's |
| `python -m telemetry load-daily --day D --source S --run N-P` | upserts `mart.cost_daily` | 0, 2 older N |
| `python -m telemetry monitor` | obskit loop (read-only on data) | 0 |
| `python -m dqkit [--only ID] [--day D] [--allow-skip ID]...` | runs `DQ_CHECKS_DIR`; records pass, fail, error and skip in `ops.dq_result` | 0 ok, 1 an error-severity check failed or was skipped (unless named by `--allow-skip`), 2 a check crashed or the config is bad |
| `python -m evals calibrate|freeze|gate ...` | evals | gate: 0 pass, 1 regression or no gated item, 3 fingerprint mismatch, 5 over budget |

Replay and live producers print `turns_sent`, `spans_dropped`, `export_failures` at exit (SDK drops counted from the
`opentelemetry.sdk` logger).

## 15. Environment

`PG_DSN` (one name for every Python service and dqkit), `LTW_AMQP_URL`, `RABBITMQ_DEFAULT_USER`,
`RABBITMQ_DEFAULT_PASS` (broker and Collector), `LTW_RABBIT_API` (management API for `monitor`), `LTW_LAKE` (span
files, gold, daily inputs), `LTW_PAYLOADS` (restricted), `LTW_EVALS`, `LTW_DATA`, `LTW_PRICE_DRILL` (drill only,
default 0), `OTEL_EXPORTER_OTLP_ENDPOINT`, `OTEL_INSTRUMENTATION_GENAI_CAPTURE_CONTENT=SPAN_ONLY`, `ANTHROPIC_API_KEY`
(from `.env`), `ALERT_WEBHOOK_URL` (optional), `DQ_CHECKS_DIR`. Grafana image `grafana/grafana-oss:12.3.1`.

## 16. Python interchange types

Frozen dataclasses passed between units (pinned after the M1.2/M1.3 integration, L-102). A change here is a change
to every reader in the "Used by" column.

```python
# traffic.wildchat (M1.2)
@dataclass(frozen=True, slots=True)
class Message:
    role: str                     # "user" or "assistant"
    content: str

@dataclass(frozen=True, slots=True)
class Turn:
    turn_identifier: int          # shared by the user and the assistant message of the turn
    conversation_hash: str
    model: str                    # e.g. "gpt-3.5-turbo-0125"
    event_time: datetime          # assistant message timestamp, tz-aware UTC
    turn_index: int               # 1-based position in the conversation
    history: tuple[Message, ...]  # earlier user and assistant messages + the current user message
    reply: str                    # assistant content
    language: str | None          # conversation-level; None -> app.language "unknown"
    country: str | None           # None -> app.tenant "unknown"
    redacted: bool                # conversation-level
    toxic: bool                   # conversation-level

# traffic.usage (M1.2)
@dataclass(frozen=True, slots=True)
class Usage:
    input_tokens: int             # cookbook count incl. the 3-token reply priming
    output_tokens: int

# genai (M1.3)
@dataclass(frozen=True, slots=True)
class SendStats:
    sent: int                     # turns (replay) or answers (assistant)
    spans_dropped: int            # SDK "Queue full, dropping" warnings
    export_failures: int          # spans in batches the exporter did not accept

@dataclass(frozen=True, slots=True)
class Producer:                   # built only by genai.setup(service, exporter, id_source=, replay_run=)
    provider: TracerProvider
    tracer: Tracer
    exporter: SpanExporter        # counting wrapper around the given exporter
    drops: logging.Handler        # counts SDK drop warnings until end_of_run
```

| Type | Built by | Used by |
|---|---|---|
| `Message`, `Turn` | `traffic.wildchat.turns(month, root)`, sorted by (event_time, turn_identifier) | `traffic.replay.replay`, `traffic.usage.rebuild_usage` |
| `Usage` | `traffic.usage.rebuild_usage(history, reply)` | `traffic.replay.replay` (default `rebuild`) |
| `Producer` | `genai.setup` | `genai.span`, `genai.chat_span`, `genai.end_of_run`, `traffic.replay.replay`, `assistant.agent.answer(..., producer=)` |
| `SendStats` | `genai.end_of_run(producer, at_ns, sent)` | `python -m traffic` (exit 1 when `spans_dropped` or `export_failures` > 0, D-018), `python -m assistant` |
