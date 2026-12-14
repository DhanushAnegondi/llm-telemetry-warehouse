insert into mart.cost_hourly
select h::timestamptz, 'traffic', f, t, 'v1', 'm1', 1, 1, 0, 0, 0, 0, c::numeric, 0
from (values
  ('2024-02-17 05:00+00', 'chat', 't1', '0.5'),
  ('2024-02-17 05:00+00', 'chat', 't2', '0.25'),
  ('2024-02-17 05:00+00', 'code', 't1', '0.1'),
  ('2024-02-17 06:00+00', 'chat', 't1', '1.0'),
  ('2024-02-16 23:00+00', 'chat', 't1', '9')
) as s(h, f, t, c);
insert into mart.cost_daily values ('2024-02-17', 'traffic', 'chat', 't1', 'v1', 'm1',
  1, 1, 0, 0, 0, 0, 1.75, 0, 1, 'h');
insert into mart.trace (trace_id, source, start_at, end_at, feature, tenant, prompt_version,
  provider, model, n_spans, n_calls, n_tools, n_errors, orphan_spans, depth, input_tokens,
  output_tokens, cache_read_tokens, cache_write_tokens, max_call_output_tokens, cost_usd,
  unpriced_calls, drill_priced, usage_source, payload_kept, first_file_id, last_file_id,
  conversation_id)
select decode(lpad(s.id::text, 32, '0'), 'hex'), 'traffic', '2024-02-17 10:00+00',
  '2024-02-17 10:01+00', 'chat', 't1', s.pv, 'p',
  case when s.calls > 0 then 'm1' else 'unknown' end,
  s.spans, s.calls, 0, 0, s.orphans, 1, 0, 0, 0, 0, s.max_out, s.cost, 0, false, 'x', false, 1, 1,
  s.conv
from (values
  (1, 'v1', 10, 1, 2, 0, 'c1', 0.2),
  (2, 'v1', 20, 1, 2, 0, 'c1', 0.3),
  (3, 'v1', 30, 1, 2, 0, 'c2', 0.5),
  (4, 'v1', 40, 1, 2, 0, 'c2', 0.05),
  (5, 'v1', 50, 1, 2, 0, 'c3', 0.01),
  (6, 'v1', 0, 0, 1, 1, null, 0),
  (7, 'v2', 100, 1, 2, 0, 'c4', 1)
) as s(id, pv, max_out, calls, spans, orphans, conv, cost);
insert into eval.dataset_version
values ('d', 1, 'p', repeat('c', 64), 10, '{}', '[2024-02-01,2024-03-01)', null, now(), null);
insert into eval.judge_version
values (repeat('a', 64), 'j', 'x', 'r1', '{}', now()),
  (repeat('b', 64), 'j', 'x', 'r1', '{}', now());
insert into eval.run (run_id, dataset, version, prompt_version, prompt_sha256, gen_model,
  judge_fingerprint, status, started_at)
select s.run_id::uuid, 'd', 1, 'v1', 'x', 'm', repeat(s.fp, 64), s.status, '2024-02-17 12:00+00'
from (values
  ('00000000-0000-0000-0000-000000000001', 'a', 'done', 8),
  ('00000000-0000-0000-0000-000000000002', 'b', 'done', 3),
  ('00000000-0000-0000-0000-000000000003', 'a', 'running', 0)
) as s(run_id, fp, status, passes);
insert into eval.judgment
select s.run_id::uuid, 'i' || g, 'answers_request', g < s.passes
from (values
  ('00000000-0000-0000-0000-000000000001', 8),
  ('00000000-0000-0000-0000-000000000002', 3),
  ('00000000-0000-0000-0000-000000000003', 0)
) as s(run_id, passes), generate_series(0, 9) as g;
insert into ops.alert (at, source, check_id, severity, subject, owner, message, dedup_key)
values ('2024-02-17 13:00+00', 'monitor', 'orphan_span_rate', 'warn', 'traffic', 'modeler',
  'orphan rate 1%', 'k1');
