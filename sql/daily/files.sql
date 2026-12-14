select file_id, path, rows
from ops.landing_file
where kind = 'spans'
  and source = %(source)s
  and event_hour >= %(lo)s
  and event_hour < %(hi)s
order by file_id
