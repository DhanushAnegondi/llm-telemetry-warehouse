select
    'unpriced_calls' as rule_id,
    encode(t.trace_id, 'hex') as trace_id,
    t.provider,
    t.model,
    t.unpriced_calls
from mart.trace as t
where t.unpriced_calls > 0
order by t.trace_id
