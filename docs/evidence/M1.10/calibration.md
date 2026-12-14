# Judge calibration: hs2-val-300-s1 (measured 2026-12-14T21:02:40+00:00)

Judge `claude-sonnet-5-5` (model id as returned by the API on every call), rubric `r1`, params `{"effort": "low", "max_tokens": 2048}`.
Fingerprint `a41f4932a4ba935b8c4edf21618d6557aa2297cf63bfe68a245c701717f55949`; judge prompt sha256 `e8f4744dd88e5763c2bfbe391c44abac763e909165ee20831555b4d9e6983c35`; pairwise prompt sha256 `e9fc2383fa3d20575bcd8d1014e878aa228d96ac6abee5b79e0c4f4cdfaced06`.
Labels: 300 HelpSteer2 validation rows, binary at >= 3 (D-010); 1 judge calls failed and are left out.
Commit `44da0fab052f05613f868462eda1e32b42d34926`; command `python -m evals calibrate --labels data/labels/hs2-val-300-s1.jsonl --pairs /home/user/Downloads/Vertical/llm-telemetry-warehouse/data/raw/helpsteer2/validation.jsonl.gz --out docs/evidence/M1.10 --budget 6`; anthropic 2.21.0; seed `hs2-val-300-s1`; CIs are 95% percentile bootstrap, 9999 resamples.

## Agreement with human labels (Cohen's kappa, judge vs human)

| Item | n | kappa | 95% CI | raw agreement | judge pass | human pass | low prevalence | passed (kappa >= 0.7) |
|---|---|---|---|---|---|---|---|---|
| answers_request | 299 | 0.284 | [0.191, 0.378] | 0.635 | 0.478 | 0.716 | False | False |
| correct | 299 | 0.155 | [0.083, 0.226] | 0.502 | 0.308 | 0.732 | False | False |
| coherent | 299 | 0.305 | [0.149, 0.454] | 0.863 | 0.849 | 0.933 | True | False |

2x2 tables (judge / human):

- answers_request: TT 124, TF 19, FT 90, FF 66
- correct: TT 81, TF 11, FT 138, FF 69
- coherent: TT 246, TF 8, FT 33, FF 12

`coherent`: humans mark 20 of 299 responses incoherent. With a positive rate this high, chance agreement p_e is close to 1, so a few disagreements on the rare negatives move kappa a lot and its CI is wide. Kappa here can show whether the judge finds those 20 negatives (it agreed on 12); it cannot show judge quality on typical, coherent responses, and raw agreement is inflated by prevalence. Read both, never one alone.

## Length bias

(judge pass rate - human pass rate) in the top verbosity tertile minus the same in the bottom tertile (tertiles by HelpSteer2 verbosity, then response length). Positive = the judge favours long responses more than humans do.

| Item | length bias | 95% CI |
|---|---|---|
| answers_request | -0.052 | [-0.202, +0.096] |
| correct | -0.155 | [-0.309, +0.006] |
| coherent | -0.192 | [-0.300, -0.086] |

## Position bias

100 HelpSteer2 prompts with two responses, judged "which is more helpful" in both orders (0 pairs failed).
- consistency (same response wins both orders): 0.920 [0.860, 0.970]
- first-position win rate (0.5 = no position preference): 0.490 [0.460, 0.515]

## Cost and latency

- calls 499, input tokens 793379, output tokens 79039, cache read 0
- spent $2.3792 of the $6.0 cap; mean $0.00476 per call
- latency p50 2.16 s, p95 3.38 s

## Failed judge calls

- c4772c7fc225626f6ea0e3591aa482da: ValueError: judge stopped with refusal
