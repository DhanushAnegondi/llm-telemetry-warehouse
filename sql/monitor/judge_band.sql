with per_day as (
  select
    left(r.judge_fingerprint, 12) || '/' || j.rubric_item as key,
    (r.finished_at at time zone 'UTC')::date as day,
    (count(*) filter (where j.pass))::int as passes,
    count(*)::int as total
  from eval.run r
  join eval.judgment j on j.run_id = r.run_id
  where r.status = 'done' and r.finished_at is not null
  group by left(r.judge_fingerprint, 12) || '/' || j.rubric_item,
    (r.finished_at at time zone 'UTC')::date
),
latest as (
  select key, max(day) as day
  from per_day
  group by key
)
select p.key, p.day, p.passes, p.total, p.day = l.day as is_latest
from per_day p
join latest l on l.key = p.key
where p.day >= l.day - 7
order by p.key, p.day
