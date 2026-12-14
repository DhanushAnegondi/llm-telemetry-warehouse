insert into mart.cost_daily as d (
  day, source, feature, tenant, prompt_version, model, traces, calls, input_tokens,
  output_tokens, cache_read_tokens, cache_write_tokens, cost_usd, unpriced_calls, max_file_id,
  price_hash
)
select
  day, source, feature, tenant, prompt_version, model, traces, calls, input_tokens,
  output_tokens, cache_read_tokens, cache_write_tokens, cost_usd, unpriced_calls, max_file_id,
  price_hash
from daily_fresh
on conflict (day, source, feature, tenant, prompt_version, model) do update set
  traces = excluded.traces, calls = excluded.calls, input_tokens = excluded.input_tokens,
  output_tokens = excluded.output_tokens, cache_read_tokens = excluded.cache_read_tokens,
  cache_write_tokens = excluded.cache_write_tokens, cost_usd = excluded.cost_usd,
  unpriced_calls = excluded.unpriced_calls, max_file_id = excluded.max_file_id,
  price_hash = excluded.price_hash
where (
  d.traces, d.calls, d.input_tokens, d.output_tokens, d.cache_read_tokens,
  d.cache_write_tokens, d.cost_usd, d.unpriced_calls, d.max_file_id, d.price_hash
) is distinct from (
  excluded.traces, excluded.calls, excluded.input_tokens, excluded.output_tokens,
  excluded.cache_read_tokens, excluded.cache_write_tokens, excluded.cost_usd,
  excluded.unpriced_calls, excluded.max_file_id, excluded.price_hash
)
