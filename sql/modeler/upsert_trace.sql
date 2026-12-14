insert into mart.trace as t (
  trace_id, source, start_at, end_at, root_name, feature, tenant, prompt_version,
  conversation_id, turn_index, language, toxic, redacted, provider, model, n_spans, n_calls,
  n_tools, n_errors, orphan_spans, depth, input_tokens, output_tokens, cache_read_tokens,
  cache_write_tokens, max_call_output_tokens, cost_usd, unpriced_calls, drill_priced,
  usage_source, payload_kept, first_file_id, last_file_id
)
values (
  %(trace_id)s, %(source)s, %(start_at)s, %(end_at)s, %(root_name)s, %(feature)s, %(tenant)s,
  %(prompt_version)s, %(conversation_id)s, %(turn_index)s, %(language)s, %(toxic)s,
  %(redacted)s, %(provider)s, %(model)s, %(n_spans)s, %(n_calls)s, %(n_tools)s, %(n_errors)s,
  %(orphan_spans)s, %(depth)s, %(input_tokens)s, %(output_tokens)s, %(cache_read_tokens)s,
  %(cache_write_tokens)s, %(max_call_output_tokens)s, %(cost_usd)s, %(unpriced_calls)s,
  %(drill_priced)s, %(usage_source)s, %(payload_kept)s, %(first_file_id)s, %(last_file_id)s
)
on conflict (trace_id) do update set
  source = excluded.source, start_at = excluded.start_at, end_at = excluded.end_at,
  root_name = excluded.root_name, feature = excluded.feature, tenant = excluded.tenant,
  prompt_version = excluded.prompt_version, conversation_id = excluded.conversation_id,
  turn_index = excluded.turn_index, language = excluded.language, toxic = excluded.toxic,
  redacted = excluded.redacted, provider = excluded.provider, model = excluded.model,
  n_spans = excluded.n_spans, n_calls = excluded.n_calls, n_tools = excluded.n_tools,
  n_errors = excluded.n_errors, orphan_spans = excluded.orphan_spans, depth = excluded.depth,
  input_tokens = excluded.input_tokens, output_tokens = excluded.output_tokens,
  cache_read_tokens = excluded.cache_read_tokens,
  cache_write_tokens = excluded.cache_write_tokens,
  max_call_output_tokens = excluded.max_call_output_tokens, cost_usd = excluded.cost_usd,
  unpriced_calls = excluded.unpriced_calls, drill_priced = excluded.drill_priced,
  usage_source = excluded.usage_source, payload_kept = excluded.payload_kept,
  first_file_id = excluded.first_file_id, last_file_id = excluded.last_file_id,
  revision = t.revision + 1
where (
  t.source, t.start_at, t.end_at, t.root_name, t.feature, t.tenant, t.prompt_version,
  t.conversation_id, t.turn_index, t.language, t.toxic, t.redacted, t.provider, t.model,
  t.n_spans, t.n_calls, t.n_tools, t.n_errors, t.orphan_spans, t.depth, t.input_tokens,
  t.output_tokens, t.cache_read_tokens, t.cache_write_tokens, t.max_call_output_tokens,
  t.cost_usd, t.unpriced_calls, t.drill_priced, t.usage_source, t.payload_kept,
  t.first_file_id, t.last_file_id
) is distinct from (
  excluded.source, excluded.start_at, excluded.end_at, excluded.root_name, excluded.feature,
  excluded.tenant, excluded.prompt_version, excluded.conversation_id, excluded.turn_index,
  excluded.language, excluded.toxic, excluded.redacted, excluded.provider, excluded.model,
  excluded.n_spans, excluded.n_calls, excluded.n_tools, excluded.n_errors,
  excluded.orphan_spans, excluded.depth, excluded.input_tokens, excluded.output_tokens,
  excluded.cache_read_tokens, excluded.cache_write_tokens, excluded.max_call_output_tokens,
  excluded.cost_usd, excluded.unpriced_calls, excluded.drill_priced, excluded.usage_source,
  excluded.payload_kept, excluded.first_file_id, excluded.last_file_id
)
returning t.trace_id, t.revision
