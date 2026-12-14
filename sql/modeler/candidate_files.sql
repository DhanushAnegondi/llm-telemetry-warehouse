with win as (
  select source, open_from
  from unnest(%(sources)s::text[], %(open_from)s::timestamptz[]) as w (source, open_from)
)
select f.file_id, f.path
from ops.landing_file as f
where f.kind = 'spans'
  and f.file_id <= %(top)s
  and (
    f.file_id > %(done)s
    or exists (
      select 1 from win where win.source = f.source and f.event_hour >= win.open_from
    )
  )
order by f.file_id
