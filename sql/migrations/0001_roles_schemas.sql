create schema if not exists ref;
create schema if not exists mart;
create schema if not exists eval;
create schema if not exists ops;

do $$
begin
  if not exists (select 1 from pg_roles where rolname = 'ltw_app') then
    create role ltw_app login;
  end if;
  if not exists (select 1 from pg_roles where rolname = 'ltw_reader') then
    create role ltw_reader login;
  end if;
end $$;

grant usage on schema ref, mart, eval, ops to ltw_app, ltw_reader;
