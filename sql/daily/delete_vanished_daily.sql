delete from mart.cost_daily as d
where d.day = %(day)s
  and d.source = %(source)s
  and not exists (
    select 1
    from daily_fresh as f
    where f.feature = d.feature
      and f.tenant = d.tenant
      and f.prompt_version = d.prompt_version
      and f.model = d.model
  )
