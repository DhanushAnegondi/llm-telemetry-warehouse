alter table ops.dq_result drop constraint dq_result_status_check;
alter table ops.dq_result
  add constraint dq_result_status_check check (status in ('pass', 'fail', 'error', 'skip'));
