select percentile_cont(0.95) within group (order by value)::float8
from ops.metric
where name = 'modeler_pass_s' and at >= %(since)s and labels->>'subject' is null
