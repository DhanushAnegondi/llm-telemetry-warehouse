select t.source, percentile_cont(0.95) within group (order by extract(epoch from
  t.closed_at - case when t.source = 'traffic' then f.landed_at else t.end_at end))::float8
from mart.trace t
join ops.landing_file f on f.file_id = t.first_file_id
where t.closed_at >= %(since)s
group by t.source
order by t.source
