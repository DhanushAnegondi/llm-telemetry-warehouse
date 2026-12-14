with daily_days as (
    select day, source, max(max_file_id) as max_file_id
    from mart.cost_daily
    group by day, source
),
source_state as (
    select
        source,
        max(wm_end_ns) as wm_ns,
        coalesce(max(eor_ns) >= max(wm_end_ns), false) as idle
    from ops.landing_file
    where kind = 'spans'
    group by source
),
hourly_days as (
    select distinct cast(h.hour at time zone 'UTC' as date) as day, h.source
    from mart.cost_hourly as h
),
due_without_daily as (
    select hd.day, hd.source
    from hourly_days as hd
    inner join source_state as s on s.source = hd.source
    where not exists (
            select 1 from daily_days as d where d.day = hd.day and d.source = hd.source
        )
        and (
            s.idle
            or s.wm_ns >= cast(
                extract(
                    epoch from (cast(hd.day as timestamp) at time zone 'UTC') + interval '27 hours'
                ) * 1000000000 as bigint
            )
        )
),
eligible as (
    select d.day, d.source
    from daily_days as d
    where d.max_file_id >= coalesce((
        select max(f.file_id)
        from ops.landing_file as f
        where f.kind = 'spans'
            and f.source = d.source
            and f.event_hour >= (cast(d.day as timestamp) at time zone 'UTC') - interval '1 hour'
            and f.event_hour < (cast(d.day as timestamp) at time zone 'UTC') + interval '25 hours'
    ), 0)
    union all
    select day, source from due_without_daily
),
hourly as (
    select
        cast(h.hour at time zone 'UTC' as date) as day,
        h.source, h.feature, h.tenant, h.prompt_version, h.model,
        cast(sum(h.traces) as numeric) as traces,
        cast(sum(h.calls) as numeric) as calls,
        cast(sum(h.input_tokens) as numeric) as input_tokens,
        cast(sum(h.output_tokens) as numeric) as output_tokens,
        cast(sum(h.cache_read_tokens) as numeric) as cache_read_tokens,
        cast(sum(h.cache_write_tokens) as numeric) as cache_write_tokens,
        sum(h.cost_usd) as cost_usd,
        cast(sum(h.unpriced_calls) as numeric) as unpriced_calls
    from mart.cost_hourly as h
    inner join eligible as e
        on e.day = cast(h.hour at time zone 'UTC' as date) and e.source = h.source
    group by 1, 2, 3, 4, 5, 6
),
daily as (
    select
        d.day, d.source, d.feature, d.tenant, d.prompt_version, d.model,
        cast(d.traces as numeric) as traces,
        cast(d.calls as numeric) as calls,
        cast(d.input_tokens as numeric) as input_tokens,
        cast(d.output_tokens as numeric) as output_tokens,
        cast(d.cache_read_tokens as numeric) as cache_read_tokens,
        cast(d.cache_write_tokens as numeric) as cache_write_tokens,
        d.cost_usd,
        cast(d.unpriced_calls as numeric) as unpriced_calls
    from mart.cost_daily as d
    inner join eligible as e on e.day = d.day and e.source = d.source
),
paired as (
    select
        coalesce(d.day, h.day) as day,
        coalesce(d.source, h.source) as source,
        coalesce(d.feature, h.feature) as feature,
        coalesce(d.tenant, h.tenant) as tenant,
        coalesce(d.prompt_version, h.prompt_version) as prompt_version,
        coalesce(d.model, h.model) as model,
        d.source is null as daily_missing,
        h.source is null as hourly_missing,
        d.traces as d_traces, h.traces as h_traces,
        d.calls as d_calls, h.calls as h_calls,
        d.input_tokens as d_input_tokens, h.input_tokens as h_input_tokens,
        d.output_tokens as d_output_tokens, h.output_tokens as h_output_tokens,
        d.cache_read_tokens as d_cache_read_tokens, h.cache_read_tokens as h_cache_read_tokens,
        d.cache_write_tokens as d_cache_write_tokens, h.cache_write_tokens as h_cache_write_tokens,
        d.cost_usd as d_cost_usd, h.cost_usd as h_cost_usd,
        d.unpriced_calls as d_unpriced_calls, h.unpriced_calls as h_unpriced_calls
    from daily as d
    full outer join hourly as h
        on h.day = d.day and h.source = d.source and h.feature = d.feature
        and h.tenant = d.tenant and h.prompt_version = d.prompt_version and h.model = d.model
)
select
    case when daily_missing then 'group_missing_in_daily' else 'group_missing_in_hourly' end
        as rule_id,
    cast(day as text) as day, source, feature, tenant, prompt_version, model,
    cast(null as text) as measure, cast(null as numeric) as daily_value,
    cast(null as numeric) as hourly_value
from paired
where daily_missing or hourly_missing
union all
select
    'measure_differs', cast(p.day as text), p.source, p.feature, p.tenant, p.prompt_version,
    p.model, m.measure, m.daily_value, m.hourly_value
from paired as p
cross join lateral (
    values
        ('traces', p.d_traces, p.h_traces),
        ('calls', p.d_calls, p.h_calls),
        ('input_tokens', p.d_input_tokens, p.h_input_tokens),
        ('output_tokens', p.d_output_tokens, p.h_output_tokens),
        ('cache_read_tokens', p.d_cache_read_tokens, p.h_cache_read_tokens),
        ('cache_write_tokens', p.d_cache_write_tokens, p.h_cache_write_tokens),
        ('cost_usd', p.d_cost_usd, p.h_cost_usd),
        ('unpriced_calls', p.d_unpriced_calls, p.h_unpriced_calls)
) as m (measure, daily_value, hourly_value)
where not p.daily_missing and not p.hourly_missing
    and m.daily_value is distinct from m.hourly_value
order by rule_id, day, source, feature, measure
