with per_day as (
  select
    t.prompt_version as key,
    (t.start_at at time zone 'UTC')::date as day,
    percentile_cont(0.95) within group (order by t.max_call_output_tokens) as value
  from mart.trace t
  where t.n_calls > 0
    and t.start_at >= (select max(start_at) from mart.trace) - interval '9 days'
  group by t.prompt_version, (t.start_at at time zone 'UTC')::date
),
latest as (
  select key, max(day) as day
  from per_day
  group by key
)
select p.key, p.day, p.value::float8, p.day = l.day as is_latest
from per_day p
join latest l on l.key = p.key
where p.day >= l.day - 7
order by p.key, p.day
