delete from mart.cost_hourly as h
where h.hour = any(%(hours)s::timestamptz[])
  and not exists (
    select 1
    from mart.trace as t
    where t.hour = h.hour
      and t.source = h.source
      and t.feature = h.feature
      and t.tenant = h.tenant
      and t.prompt_version = h.prompt_version
      and t.model = h.model
      and t.n_calls > 0
  )
