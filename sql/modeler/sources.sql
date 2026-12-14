select source, max(wm_end_ns), max(eor_ns), min(event_hour)
from ops.landing_file
where kind = 'spans' and file_id <= %(top)s
group by source
