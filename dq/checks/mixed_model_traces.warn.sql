select
    'mixed_model_trace' as rule_id,
    encode(t.trace_id, 'hex') as trace_id,
    t.source,
    t.n_calls
from mart.trace as t
where t.model = 'mixed'
order by t.trace_id
