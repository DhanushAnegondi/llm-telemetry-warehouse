select
    'drill_priced' as rule_id,
    encode(t.trace_id, 'hex') as trace_id,
    t.start_at,
    t.cost_usd
from mart.trace as t
where t.drill_priced
order by t.trace_id
