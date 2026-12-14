create table eval.dataset_version (
  dataset text not null,
  version int not null check (version >= 1),
  path text not null unique,
  sha256 text not null check (length(sha256) = 64),
  n_items int not null check (n_items > 0),
  sampler jsonb not null,
  source_window tstzrange not null,
  parent_version int,
  created_at timestamptz not null default now(),
  deleted_at timestamptz,
  primary key (dataset, version)
);

create table eval.judge_version (
  fingerprint text primary key check (length(fingerprint) = 64),
  judge_model text not null,
  prompt_sha256 text not null,
  rubric_version text not null,
  params jsonb not null,
  registered_at timestamptz not null default now()
);

create table eval.calibration (
  fingerprint text not null references eval.judge_version,
  rubric_item text not null check (rubric_item in ('answers_request', 'correct', 'coherent')),
  label_set text not null,
  n int not null,
  kappa numeric(6, 4) not null,
  kappa_ci_low numeric(6, 4) not null,
  kappa_ci_high numeric(6, 4) not null,
  judge_pass_rate numeric(6, 4) not null,
  human_pass_rate numeric(6, 4) not null,
  low_prevalence boolean not null,
  position_consistency numeric(6, 4),
  length_bias numeric(6, 4),
  length_bias_ci_low numeric(6, 4),
  length_bias_ci_high numeric(6, 4),
  passed boolean not null,
  run_at timestamptz not null,
  primary key (fingerprint, rubric_item, label_set)
);

create table eval.run (
  run_id uuid primary key,
  dataset text not null,
  version int not null,
  prompt_version text not null,
  prompt_sha256 text not null,
  gen_model text not null,
  judge_fingerprint text not null references eval.judge_version,
  status text not null check (status in ('running', 'done', 'blocked', 'over_budget')),
  cost_usd numeric(14, 6) not null default 0,
  started_at timestamptz not null,
  finished_at timestamptz,
  foreign key (dataset, version) references eval.dataset_version
);

create table eval.judgment (
  run_id uuid not null references eval.run,
  item_id text not null,
  rubric_item text not null check (rubric_item in ('answers_request', 'correct', 'coherent')),
  pass boolean not null,
  rationale text,
  primary key (run_id, item_id, rubric_item)
);

grant select, insert on eval.dataset_version, eval.judge_version, eval.calibration to ltw_app;
grant update (deleted_at) on eval.dataset_version to ltw_app;
grant select, insert on eval.run, eval.judgment to ltw_app;
grant update (status, cost_usd, finished_at) on eval.run to ltw_app;
grant update (rationale) on eval.judgment to ltw_app;
grant select on eval.dataset_version, eval.judge_version, eval.calibration, eval.run to ltw_reader;
grant select (run_id, item_id, rubric_item, pass) on eval.judgment to ltw_reader;
