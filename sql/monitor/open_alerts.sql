select dedup_key
from ops.alert
where source = 'obskit'
  and check_id = any(%(check_ids)s)
  and position('#closed-' in dedup_key) = 0
