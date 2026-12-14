with daily_days as (
    select day, source, max(max_file_id) as max_file_id
    from mart.cost_daily
    group by day, source
),
manifest as (
    select
        d.day,
        d.source,
        d.max_file_id as daily_max_file_id,
        (
            select max(f.file_id)
            from ops.landing_file as f
            where f.kind = 'spans'
                and f.source = d.source
                and f.event_hour >= (cast(d.day as timestamp) at time zone 'UTC') - interval '1 hour'
                and f.event_hour < (cast(d.day as timestamp) at time zone 'UTC') + interval '25 hours'
        ) as manifest_last_file_id
    from daily_days as d
)
select
    'daily_older_than_manifest' as rule_id,
    cast(day as text) as day,
    source,
    daily_max_file_id,
    manifest_last_file_id
from manifest
where manifest_last_file_id > daily_max_file_id
order by day, source
