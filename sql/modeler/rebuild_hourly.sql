with fresh as (
  select
    hour, source, feature, tenant, prompt_version, model,
    count(*) as traces,
    sum(n_calls) as calls,
    sum(input_tokens) as input_tokens,
    sum(output_tokens) as output_tokens,
    sum(cache_read_tokens) as cache_read_tokens,
    sum(cache_write_tokens) as cache_write_tokens,
    sum(cost_usd) as cost_usd,
    sum(unpriced_calls) as unpriced_calls
  from mart.trace
  where hour = any(%(hours)s::timestamptz[]) and n_calls > 0
  group by hour, source, feature, tenant, prompt_version, model
)
insert into mart.cost_hourly as h (
  hour, source, feature, tenant, prompt_version, model, traces, calls, input_tokens,
  output_tokens, cache_read_tokens, cache_write_tokens, cost_usd, unpriced_calls
)
select
  hour, source, feature, tenant, prompt_version, model, traces, calls, input_tokens,
  output_tokens, cache_read_tokens, cache_write_tokens, cost_usd, unpriced_calls
from fresh
on conflict (hour, source, feature, tenant, prompt_version, model) do update set
  traces = excluded.traces, calls = excluded.calls, input_tokens = excluded.input_tokens,
  output_tokens = excluded.output_tokens, cache_read_tokens = excluded.cache_read_tokens,
  cache_write_tokens = excluded.cache_write_tokens, cost_usd = excluded.cost_usd,
  unpriced_calls = excluded.unpriced_calls
where (
  h.traces, h.calls, h.input_tokens, h.output_tokens, h.cache_read_tokens,
  h.cache_write_tokens, h.cost_usd, h.unpriced_calls
) is distinct from (
  excluded.traces, excluded.calls, excluded.input_tokens, excluded.output_tokens,
  excluded.cache_read_tokens, excluded.cache_write_tokens, excluded.cost_usd,
  excluded.unpriced_calls
)
