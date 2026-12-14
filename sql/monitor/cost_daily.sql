with per_day as (
  select feature as key, day, sum(cost_usd)::float8 as value
  from mart.cost_daily
  group by feature, day
),
latest as (
  select key, max(day) as day
  from per_day
  group by key
)
select p.key, p.day, p.value, p.day = l.day as is_latest
from per_day p
join latest l on l.key = p.key
where p.day >= l.day - 7
order by p.key, p.day
