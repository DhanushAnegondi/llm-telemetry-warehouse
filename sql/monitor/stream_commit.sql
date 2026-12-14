select coalesce(max(last_offset) + 1, 0) as next_offset, max(committed_at) as committed_at
from ops.stream_commit
where stream = %(stream)s
