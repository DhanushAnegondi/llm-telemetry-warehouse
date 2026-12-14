with newest as (
  select source, max(hour) as hour
  from mart.trace
  group by source
)
select t.source, sum(t.orphan_spans)::bigint as orphans, sum(t.n_spans)::bigint as spans
from mart.trace t
join newest n on n.source = t.source and t.hour > n.hour - interval '24 hours'
group by t.source
order by t.source
