select
    'event_hour_before_2023_04' as rule_id,
    f.file_id, f.source, f.first_offset, f.event_hour, f.landed_at
from ops.landing_file as f
where f.event_hour < timestamptz '2023-04-01 00:00+00'
union all
select
    'event_hour_after_landed_plus_1h',
    f.file_id, f.source, f.first_offset, f.event_hour, f.landed_at
from ops.landing_file as f
where f.event_hour > f.landed_at + interval '1 hour'
order by rule_id, file_id
