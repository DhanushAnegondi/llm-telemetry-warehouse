create table mart.trace (
  trace_id bytea primary key check (length(trace_id) = 16),
  source text not null check (source in ('traffic', 'assistant', 'other')),
  start_at timestamptz not null,
  end_at timestamptz not null check (end_at >= start_at),
  hour timestamptz not null
    generated always as (date_trunc('hour', start_at at time zone 'UTC') at time zone 'UTC') stored,
  root_name text,
  feature text not null,
  tenant text not null,
  prompt_version text not null,
  conversation_id text,
  turn_index int,
  language text,
  toxic boolean,
  redacted boolean,
  provider text not null,
  model text not null,
  n_spans int not null,
  n_calls int not null,
  n_tools int not null,
  n_errors int not null,
  orphan_spans int not null,
  depth int not null,
  input_tokens bigint not null,
  output_tokens bigint not null,
  cache_read_tokens bigint not null,
  cache_write_tokens bigint not null,
  max_call_output_tokens int not null,
  cost_usd numeric(20, 12) not null,
  unpriced_calls int not null,
  drill_priced boolean not null,
  usage_source text not null,
  payload_kept boolean not null,
  first_file_id bigint not null,
  last_file_id bigint not null,
  revision int not null default 1,
  closed_at timestamptz not null default now(),
  check (cache_read_tokens + cache_write_tokens <= input_tokens),
  check (n_calls > 0 or (model = 'unknown' and cost_usd = 0))
);
create index trace_hour on mart.trace (source, hour);
create index trace_span on mart.trace (start_at, end_at);

create table mart.cost_hourly (
  hour timestamptz not null check (extract(epoch from hour) % 3600 = 0),
  source text not null,
  feature text not null,
  tenant text not null,
  prompt_version text not null,
  model text not null,
  traces int not null,
  calls int not null,
  input_tokens bigint not null,
  output_tokens bigint not null,
  cache_read_tokens bigint not null,
  cache_write_tokens bigint not null,
  cost_usd numeric(24, 12) not null,
  unpriced_calls int not null,
  primary key (hour, source, feature, tenant, prompt_version, model)
);

create table mart.cost_daily (
  day date not null,
  source text not null,
  feature text not null,
  tenant text not null,
  prompt_version text not null,
  model text not null,
  traces int not null,
  calls int not null,
  input_tokens bigint not null,
  output_tokens bigint not null,
  cache_read_tokens bigint not null,
  cache_write_tokens bigint not null,
  cost_usd numeric(24, 12) not null,
  unpriced_calls int not null,
  max_file_id bigint not null,
  price_hash text not null,
  primary key (day, source, feature, tenant, prompt_version, model)
);

grant select, insert, update on mart.trace to ltw_app;
grant select, insert, update, delete on mart.cost_hourly, mart.cost_daily to ltw_app;
grant select on mart.trace, mart.cost_hourly, mart.cost_daily to ltw_reader;
