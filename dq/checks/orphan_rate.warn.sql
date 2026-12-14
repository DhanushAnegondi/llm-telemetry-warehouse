with last_hour as (
    select source, max(hour) as hour
    from mart.trace
    group by source
),
window_sums as (
    select
        t.source,
        sum(t.orphan_spans) as orphan_spans,
        sum(t.n_spans) as n_spans
    from mart.trace as t
    inner join last_hour as l on l.source = t.source
    where t.hour >= l.hour - interval '23 hours'
    group by t.source
),
rates as (
    select
        source,
        orphan_spans,
        n_spans,
        cast(orphan_spans as numeric) / nullif(n_spans, 0) as rate
    from window_sums
)
select
    case
        when rate > 0.01 then 'orphan_rate_over_1pct'
        else 'orphan_rate_over_0_1pct'
    end as rule_id,
    source,
    orphan_spans,
    n_spans,
    round(rate, 6) as rate
from rates
where rate > 0.001
order by source
