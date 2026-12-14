with daily_days as (
    select day, source, max(max_file_id) as max_file_id
    from mart.cost_daily
    group by day, source
),
source_state as (
    select
        source,
        max(wm_end_ns) as wm_ns,
        coalesce(max(eor_ns) >= max(wm_end_ns), false) as idle
    from ops.landing_file
    where kind = 'spans'
    group by source
),
hourly_days as (
    select distinct cast(h.hour at time zone 'UTC' as date) as day, h.source
    from mart.cost_hourly as h
),
due_without_daily as (
    select hd.day, hd.source
    from hourly_days as hd
    inner join source_state as s on s.source = hd.source
    where not exists (
            select 1 from daily_days as d where d.day = hd.day and d.source = hd.source
        )
        and (
            s.idle
            or s.wm_ns >= cast(
                extract(
                    epoch from (cast(hd.day as timestamp) at time zone 'UTC') + interval '27 hours'
                ) * 1000000000 as bigint
            )
        )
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
union all
select
    'daily_missing_for_due_day',
    cast(day as text),
    source,
    cast(null as bigint),
    cast(null as bigint)
from due_without_daily
order by rule_id, day, source
