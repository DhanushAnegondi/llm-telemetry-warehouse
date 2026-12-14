select name, sum(value)::float8
from ops.metric
where name = any(%(names)s) and at >= %(since)s and labels->>'subject' is null
group by name
