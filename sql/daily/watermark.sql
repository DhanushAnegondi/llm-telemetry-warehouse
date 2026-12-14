select max(wm_end_ns), max(eor_ns)
from ops.landing_file
where kind = 'spans' and source = %(source)s
