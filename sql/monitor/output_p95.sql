with traces as (
  select
    t.prompt_version as key,
    (t.start_at at time zone 'UTC')::date as day,
    t.max_call_output_tokens as tokens
  from mart.trace t
  where t.n_calls > 0
    and t.start_at >= (select max(start_at) from mart.trace) - interval '9 days'
),
latest as (
  select key, max(day) as day
  from traces
  group by key
)
select
  l.key,
  l.day,
  (percentile_cont(0.95) within group (order by t.tokens) filter (where t.day = l.day))::float8
    as value,
  (percentile_cont(0.95) within group (order by t.tokens)
    filter (where t.day >= l.day - 7 and t.day < l.day))::float8 as baseline
from latest l
join traces t on t.key = l.key
group by l.key, l.day
order by l.key
