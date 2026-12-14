-- A gate run that judged no item ends as failed, never done (M1.10 review, item 4).
alter table eval.run drop constraint run_status_check;
alter table eval.run add constraint run_status_check
  check (status in ('running', 'done', 'blocked', 'over_budget', 'failed'));
