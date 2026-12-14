create table ops.stream_commit (
  consumer_id text not null,
  stream text not null,
  first_offset bigint not null,
  last_offset bigint not null,
  n_in int not null,
  n_out int not null,
  n_dlq int not null,
  spans_decoded int not null,
  spans_landed int not null,
  spans_dup int not null,
  spans_invalid int not null,
  committed_at timestamptz not null default now(),
  primary key (consumer_id, stream, first_offset),
  check (last_offset >= first_offset),
  check (n_in = n_out + n_dlq),
  check (spans_decoded = spans_landed + spans_dup + spans_invalid)
);

create table ops.landing_file (
  file_id bigint generated always as identity primary key,
  kind text not null check (kind in ('spans', 'payloads')),
  source text not null check (source in ('traffic', 'assistant', 'other')),
  stream text not null,
  first_offset bigint not null,
  last_offset bigint not null,
  event_hour timestamptz not null check (extract(epoch from event_hour) % 3600 = 0),
  path text not null unique,
  rows int not null check (rows > 0),
  bytes bigint not null,
  wm_end_ns bigint not null,
  eor_ns bigint,
  landed_at timestamptz not null default now(),
  unique (kind, source, stream, first_offset, event_hour)
);
create index landing_file_hour on ops.landing_file (kind, source, event_hour);

create table ops.job_watermark (
  job text primary key,
  value bigint not null
);

create table ops.alert (
  alert_id bigint generated always as identity primary key,
  at timestamptz not null,
  source text not null,
  check_id text not null,
  severity text not null check (severity in ('info', 'warn', 'page')),
  subject text not null,
  owner text not null,
  message text not null,
  dedup_key text not null unique
);

create table ops.metric (
  at timestamptz not null,
  name text not null,
  labels jsonb not null,
  value double precision not null
);
create index metric_name_at on ops.metric (name, at);

create table ops.dq_result (
  run_id uuid not null,
  check_id text not null,
  ran_at timestamptz not null,
  status text not null check (status in ('pass', 'fail', 'error')),
  violations int not null,
  sample jsonb,
  primary key (run_id, check_id)
);

grant select, insert on ops.stream_commit, ops.metric, ops.dq_result to ltw_app;
grant select, insert, delete on ops.landing_file to ltw_app;
grant select, insert, update on ops.job_watermark, ops.alert to ltw_app;
grant select on ops.alert, ops.metric, ops.dq_result to ltw_reader;
