select
    'trace_multi_source' as rule_id,
    encode(t.trace_id, 'hex') as trace_id,
    t.source,
    string_agg(distinct f.source, ',' order by f.source) as file_sources
from mart.trace as t
inner join ops.landing_file as f
    on f.file_id in (t.first_file_id, t.last_file_id)
where f.kind = 'spans'
group by t.trace_id, t.source
having bool_or(f.source <> t.source)
order by t.trace_id
