select
    'run_under_uncalibrated_fingerprint' as rule_id,
    cast(r.run_id as text) as run_id,
    r.judge_fingerprint,
    r.status
from eval.run as r
where exists (select 1 from eval.judgment as j where j.run_id = r.run_id)
    and not exists (
        select 1 from eval.calibration as c where c.fingerprint = r.judge_fingerprint
    )
order by r.run_id
