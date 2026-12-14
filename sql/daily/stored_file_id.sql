select max(max_file_id)
from mart.cost_daily
where day = %(day)s and source = %(source)s
