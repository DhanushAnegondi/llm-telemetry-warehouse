# M2.0 root cause: anomalies A, B, C of the M1.13 dirty run

run_id 2026-12-14-M2.0. Evidence: `before.txt` (dirty stack, decoded stream, before the reset),
`after.txt` (clean stack, same day replayed once). The stream probes ran inside `ltw-lander` with
the lander's own `telemetry.otlp.decode` and `telemetry.pii.patterns(collector/config.yaml)`; they
print counts, service names, attribute keys and AnyValue branches, never content. The join for A
ran on the evidence copy (pg_dump of `ops` and `mart`, tar of `data/lake`, kept outside the repo).

## A. `cost_hourly` short 128 calls ($9.83) in hours 21-23; 128 traces as source `other`

Hypothesis: the 128 traces also exist in the stream as spans from another producer with the same
deterministic ids, published earlier (lower offset); the modeler dedups `(trace_id, span_id)`
across sources on the lowest offset, so those copies win, while Spark reads only `source=traffic`
files. Refuted if the 128 `other` traces are not the trace ids shared between `source=other` and
`source=traffic` files, or if their copies are later.

Evidence (`before.txt`, stream probe; join on the evidence copy):
- the stream held 256 `chat_turn` + 257 `chat` spans with `service.name` `spike` and no
  `app.replay_run`: `scripts/spikes/s3_message_size.py` sends real WildChat turns of 2024-02-17
  with the replay's id scheme (`sha256("wildchat-1m:" + turn_identifier)`, line 53) under
  `service.name` `spike` (`scripts/spikes/common.py:54`);
- 256 span keys were seen under two sources, all first under `other` (spike);
- lake copy: 128 trace ids in both `source=other` and `source=traffic` files; their `other`
  copies are 128 `chat_turn` + 128 `chat`, none with usage, at stream offsets 0..1, the traffic
  copies at 112..114; event hours 21 (66 spans), 22 (142), 23 (48);
- `mart.trace` source `other`: 139 rows, all 128 shared traces among them (0 missing), cost 0.

Verdict: confirmed. Dev-data contamination, not a modeler or Spark defect on clean input. The
lowest-offset copy was the spike's (no usage, cost 0, source `other`), so `cost_hourly` for
`traffic` lost those 128 calls; the daily job read only traffic files and kept them. The clean
rerun has hourly = daily to the cent (below).

Proposed fix (latent, not needed for the month run): a trace id seen under two sources is merged
by the modeler and split by `daily` without a signal. Add a dq check
`trace_source_conflict.error.sql` (trace ids in span files of more than one source), or key the
modeler's dedup on `(source, trace_id, span_id)` like the daily job. Spikes and tests use their
own stream (see B).

## B. lander counted 7 invalid spans and 43 `lander_pii_hits`

Hypothesis B1: the invalid spans come from a test fixture published straight to the dev stream.
Refuted if they carry replay attributes or came through the Collector.

Evidence: 12 invalid spans in the stream at the reset (the 7 of M1.13 at offsets 6, 8, 10, 12,
33, 53, 66; 5 later at 117..125). Each: `service.name` `traffic`, no `app.replay_run`, name
`chat`, 16- and 8-byte ids (so all-zero ids), no attributes. Each sits in a message followed by
one holding an `assistant` span with an email in `gen_ai.input.messages` and no
`redaction.masked.count`: the pair `MSG_A`, `MSG_B` that
`tests/integration/test_lander.py:191-199`
(`test_lands_messages_published_to_otlp_spans_on_the_running_broker`) publishes to `otlp_spans`
on the dev broker with `publish_batch`, past the Collector. Each integration run adds one pair.

Verdict B1: confirmed, test leftovers. The lander is right to count them invalid (design 6).

Hypothesis B2: the PII hits are not Collector misses on the replay's JSON-string content. Refuted
if a pattern matches replayed content after the Collector.

Evidence: lander decode on kept payloads gives 42 hits in each of offsets 0 and 2 (`spike`,
source `other`, `gen_ai.input.messages` as `array_value`) and 1 in each test `MSG_B`
(`assistant`, `string_value`, pattern 0 = email, fixture `bob@example.com`). Both patterns over
every content string of the dirty stream: 0 hits on the 5,208 content attributes of each replay
run (`r-2024-02-17`, `r-2024-02-17-smoke`), 289 spans of each run masked by the Collector. 43 at
M1.13 = 42 (spike, offsets 0 and 2 deduped in one flush) + 1 (seven identical `MSG_B` deduped in
one flush).

Verdict B2: confirmed. 42 are real WildChat text matching the patterns inside the S-3 spike's
structured content, which the Collector redaction does not mask (S-1, the reason for D-015);
today's producers send JSON strings and the Collector masks them. 1 is the synthetic test address
that never passed the Collector. No pattern the Collector misses on the current path; no lander
bug. Clean run: `lander_pii_hits` 0, 0 invalid.

Proposed fix: `tests/integration/test_lander.py:191` declares and deletes its own stream
(`otlp_spans_test_<uuid4>`, passed to `run_lander` instead of `lander.STREAM`), and
`scripts/spikes/common.py` gets its own stream name too. Failing scenario today: run
`pytest tests/integration/test_lander.py` against the dev stack, then `make replay`:
`spans_invalid` and `lander_pii_hits` each rise by 1.

## C. modeler logged `span_conflicts=48 calls_without_usage=24` every pass

Hypothesis: the counters summed over every candidate trace of a pass (`ready`), including stored
traces re-read because `open_from` keeps the window open, instead of the traces the pass wrote.
Refuted if a pass on the current code reports non-zero counters on a stream with no conflicts.

Evidence: `fed241f` changed the sums at `src/telemetry/modeler.py:144-146` from `ready` to
`written`. The dirty stream held 258 span keys with more than one body and 268 `chat` spans
without usage (256 spike, 12 test `assistant`): the 48 and 24 came from those, re-counted each
pass. Clean run: 6 modeler passes with work, each `span_conflicts=0 calls_without_usage=0
bad_usage_calls=0`, later empty passes log zeros; the clean stream has 0 conflicting keys and 0
`chat` spans without usage, so 0 is the right count.

Verdict: confirmed and already fixed by `fed241f`. No further change.

## Clean run (dev stack reset per `docs/runbook.md`, one replay of 2024-02-17)

- replay: `turns_sent=2604 spans_dropped=0 export_failures=0`; stream 50 messages, all
  `service.name` `traffic`, run `r-2024-02-17` (2,604 `chat_turn`, 2,604 `chat`, 1 end marker).
- lander: read 5,209 = landed 5,209 + dup 0 + invalid 0; `n_dlq` 0; `lander_pii_hits` 0.
- `mart.trace`: traffic only, 2,604 traces, 2,604 calls: gpt-4-1106-preview 1,700
  ($71.754040), gpt-3.5-turbo-0125 819 ($0.765252), gpt-3.5-turbo-0613 85 ($0.1762795).
- `mart.cost_hourly`: 24 hours, 470 rows, 2,604 calls, $72.6955715. `mart.cost_daily` (gold
  `rows=2604`, 95 groups): 2,604 calls, $72.6955715. Per-group diff on traces, calls, tokens and
  cost: 0 rows; dq `hourly_vs_daily` pass.
- `make dq`: 14 pass, 3 skip, 1 error (`trace_vs_gold`, E below). Skips: `assistant_usage` (no
  live agent run, no `usage.jsonl`), `eval_version_immutable` (`LTW_EVALS` unset),
  `invoice_month` (invoice file comes with M3.2).
- `monitor --once`: 16 checks, 5 new alerts: 4 info (`cost_vs_baseline` x2,
  `output_tokens_p95`, `unroutable`: no baseline yet on a fresh stack), 1 warn
  (`content_not_json` 29, D below).

## Found on the clean run

D. `content_not_json` 29. Hypothesis: the Collector masks the serialized JSON string, and a match
that starts inside a JSON escape leaves an invalid escape. Refuted if a failing string has no mask
or its mask is away from a backslash. Evidence (probe3, clean stream): 29 content strings fail
`json.loads`, all 29 marked by the Collector and holding `****`: 27 `Invalid \escape` (the email
class `[A-Za-z0-9._%+-]+` takes the letter of a preceding `\n`, `\t` or `\u`), 2
`Invalid \uXXXX escape` (the phone pattern takes the hex digits of a `\uXXXX`). Verdict:
confirmed, a gap of D-015 (regex on serialized JSON). The lander keeps those payloads as a JSON
string literal, as designed; content stays masked; no span or cost effect. Proposed fix: at
`src/telemetry/otlp.py:195`, on `ValueError`, retry `json.loads` after replacing `\****` and
`\u****` by `****`, counted apart (`content_mask_repaired`); test
`test_a_mask_that_ate_a_json_escape_still_lands_structured_content` on a hand-made string. The
producers cannot avoid `\n` escapes, so a regex change alone does not close it.

E. `make dq` error `trace_vs_gold`: `ArrowTypeError: Unable to merge: Field source has
incompatible types: string vs dictionary`. Cause: `dq/checks/trace_vs_gold.error.py:49` calls
`pq.read_table(files, ...)` on files under `source=traffic/day=.../`; pyarrow infers a hive
partition `source` (dictionary) while the gold file has a `source` column (string). Repro on the
real gold run: default fails, `partitioning=None` reads 2,604 rows. Proposed diff: add
`partitioning=None` to that call; regression test: the check on a gold file written under
`source=traffic/day=D/run-N-P/` with a `source` column. Until it runs green, trace-to-gold
equality on real data is unproven.
