with traced as (
    select
        t.hour, t.source, t.feature, t.tenant, t.prompt_version, t.model,
        cast(count(*) as numeric) as traces,
        cast(sum(t.n_calls) as numeric) as calls,
        cast(sum(t.input_tokens) as numeric) as input_tokens,
        cast(sum(t.output_tokens) as numeric) as output_tokens,
        cast(sum(t.cache_read_tokens) as numeric) as cache_read_tokens,
        cast(sum(t.cache_write_tokens) as numeric) as cache_write_tokens,
        sum(t.cost_usd) as cost_usd,
        cast(sum(t.unpriced_calls) as numeric) as unpriced_calls
    from mart.trace as t
    where t.n_calls > 0
    group by t.hour, t.source, t.feature, t.tenant, t.prompt_version, t.model
),
stored as (
    select
        h.hour, h.source, h.feature, h.tenant, h.prompt_version, h.model,
        cast(h.traces as numeric) as traces,
        cast(h.calls as numeric) as calls,
        cast(h.input_tokens as numeric) as input_tokens,
        cast(h.output_tokens as numeric) as output_tokens,
        cast(h.cache_read_tokens as numeric) as cache_read_tokens,
        cast(h.cache_write_tokens as numeric) as cache_write_tokens,
        h.cost_usd,
        cast(h.unpriced_calls as numeric) as unpriced_calls
    from mart.cost_hourly as h
),
paired as (
    select
        coalesce(t.hour, s.hour) as hour,
        coalesce(t.source, s.source) as source,
        coalesce(t.feature, s.feature) as feature,
        coalesce(t.tenant, s.tenant) as tenant,
        coalesce(t.prompt_version, s.prompt_version) as prompt_version,
        coalesce(t.model, s.model) as model,
        t.source is null as traces_missing,
        s.source is null as hourly_missing,
        t.traces as t_traces, s.traces as h_traces,
        t.calls as t_calls, s.calls as h_calls,
        t.input_tokens as t_input_tokens, s.input_tokens as h_input_tokens,
        t.output_tokens as t_output_tokens, s.output_tokens as h_output_tokens,
        t.cache_read_tokens as t_cache_read_tokens, s.cache_read_tokens as h_cache_read_tokens,
        t.cache_write_tokens as t_cache_write_tokens, s.cache_write_tokens as h_cache_write_tokens,
        t.cost_usd as t_cost_usd, s.cost_usd as h_cost_usd,
        t.unpriced_calls as t_unpriced_calls, s.unpriced_calls as h_unpriced_calls
    from traced as t
    full outer join stored as s
        on s.hour = t.hour and s.source = t.source and s.feature = t.feature
        and s.tenant = t.tenant and s.prompt_version = t.prompt_version and s.model = t.model
)
select
    case when traces_missing then 'group_missing_in_traces' else 'group_missing_in_hourly' end
        as rule_id,
    cast(hour as text) as hour, source, feature, tenant, prompt_version, model,
    cast(null as text) as measure, cast(null as numeric) as trace_value,
    cast(null as numeric) as hourly_value
from paired
where traces_missing or hourly_missing
union all
select
    'measure_differs', cast(p.hour as text), p.source, p.feature, p.tenant, p.prompt_version,
    p.model, m.measure, m.trace_value, m.hourly_value
from paired as p
cross join lateral (
    values
        ('traces', p.t_traces, p.h_traces),
        ('calls', p.t_calls, p.h_calls),
        ('input_tokens', p.t_input_tokens, p.h_input_tokens),
        ('output_tokens', p.t_output_tokens, p.h_output_tokens),
        ('cache_read_tokens', p.t_cache_read_tokens, p.h_cache_read_tokens),
        ('cache_write_tokens', p.t_cache_write_tokens, p.h_cache_write_tokens),
        ('cost_usd', p.t_cost_usd, p.h_cost_usd),
        ('unpriced_calls', p.t_unpriced_calls, p.h_unpriced_calls)
) as m (measure, trace_value, hourly_value)
where not p.traces_missing and not p.hourly_missing
    and m.trace_value is distinct from m.hourly_value
order by rule_id, hour, source, feature, measure
