select
    'trace_too_long' as rule_id,
    encode(t.trace_id, 'hex') as trace_id,
    t.source,
    t.start_at,
    t.end_at,
    t.end_at - t.start_at as duration
from mart.trace as t
where t.end_at - t.start_at > interval '1 hour'
order by t.trace_id
