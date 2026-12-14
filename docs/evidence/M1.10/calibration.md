# Judge calibration

Target: kappa >= 0.7 per rubric item (design section 10), fixed before any run. The gate (D-010) uses only items at or above it under the gating fingerprint and fails closed when there is none. Human labels: HelpSteer2 attribute >= 3, never moved.

| Label set | Rubric | Fingerprint | answers_request kappa [95% CI] | correct kappa [95% CI] | coherent kappa [95% CI] | Spent |
|---|---|---|---|---|---|---|
| hs2-val-300-s1 | r1, claude-sonnet-5-5 | `a41f4932a4ba` | 0.284 [0.191, 0.378] | 0.155 [0.083, 0.226] | 0.305 [0.149, 0.454] | $2.3792 |
| hs2-val-300-s1 | r2, claude-sonnet-5-5 | `a09d26077de6` | 0.312 [0.225, 0.401] | 0.172 [0.106, 0.239] | 0.384 [0.204, 0.549] | $1.5492 |
| hs2-val-300-s2 | r2, claude-sonnet-5-5 | `a09d26077de6` | 0.253 [0.171, 0.339] | 0.141 [0.092, 0.194] | 0.346 [0.182, 0.500] | $1.5762 |
| hs2-val-300-s3 | r3, claude-opus-5-5 | `5933988cd8df` | 0.273 [0.193, 0.353] | 0.232 [0.156, 0.311] | 0.367 [0.201, 0.524] | $2.1985 |
| hs2-val-300-s3 | r3, claude-sonnet-5-5 | `ddc572dd9cee` | 0.306 [0.215, 0.396] | 0.190 [0.115, 0.268] | 0.374 [0.182, 0.553] | $1.1507 |

## r3 pre-registration

Written 2026-12-14 before any r3 judge call and committed before the runs (D-020, run_id
2026-12-14-M1.10-r3). Nothing below changes after the runs.

- Label set `hs2-val-300-s3`: 300 rows drawn by `python -m evals labels` (stratified on
  helpfulness, seed = the set name) from the 438 validation rows in neither s1 nor s2. It shares
  no item with s1 or s2 (test `test_the_real_s1_s2_s3_label_sets_are_pairwise_disjoint`). File
  sha256 starts `8d7c089ad7b346a2`. Human labels: attribute >= 3, unchanged. Human pass rates
  0.717 / 0.740 / 0.950 (coherent is low prevalence).
- Rubric r3 = `judge-r2.md` plus 9 anchors taken from s1 (dev) only, by the fixed rule in
  `evals.calibrate.anchors`. Per rubric item and human level 4, 3 and 2 (both sides of the >= 3
  bar), the rule takes the first unused s1 row in item_id order at that level with prompt +
  response <= 1,500 characters. That gives 3 per item, 9 in all. Each anchor shows all three
  human levels. No row was hand-picked. Built by `python -m evals anchors --labels
  data/labels/hs2-val-300-s1.jsonl --base r2 --rubric r3`; prompt sha256 `b5e330338826a7476399b750e75d5a8598f89953be683c1ae6c7cf51c74a4bd9`.
- Fingerprints. Both send params {'max_tokens': 2048, 'effort': 'low'}: adaptive thinking with no thinking parameter (Opus
  5.5 cannot disable thinking), structured output, and the system prompt as a cached block.
  - Sonnet 5.5 + r3: `ddc572dd9cee7b3b945547015259531cc05228994fe9e6ab37dbbe85d3a1a1b2`
  - Opus 5.5 + r3: `5933988cd8df0c3cc0d268b9b7803bfef3792ec7109b8975d7cea7abad751782`
- Target: kappa >= 0.7 per item, fixed. Gated items under a fingerprint = the items at or above
  0.7 on s3. With none, the gate fails closed.
- Runs: each fingerprint once on s3, no reruns. A run that fails or stops over budget is
  reported as it is.
- Cost cap: $8 in total. Sonnet point run $2.50, Opus point run $4.00, and one Opus pairwise run
  $1.50 if it is needed.
- Position bias, for the better fingerprint (higher mean kappa over the three items on s3). If
  that is Sonnet, the r1 measurement stands (same model and pairwise prompt `pair-r1`:
  consistency 0.920). If it is Opus, one pairwise run: 100 pairs, both orders, `pair-r1`, cap
  $1.50. Length bias comes from each point run.
- Planned cost (estimate, not measured): Sonnet about $1.3, Opus about $2.8 per 300 items, with
  the 3.2K-token rubric read from cache after the first calls.

## hs2-val-300-s1, rubric r1, claude-sonnet-5-5 (measured 2026-12-14T21:02:40+00:00)

Judge `claude-sonnet-5-5` (model id as returned by the API on every call), rubric `r1`, params `{"effort": "low", "max_tokens": 2048}`.
Fingerprint `a41f4932a4ba935b8c4edf21618d6557aa2297cf63bfe68a245c701717f55949`; judge prompt sha256 `e8f4744dd88e5763c2bfbe391c44abac763e909165ee20831555b4d9e6983c35`; pairwise prompt sha256 `e9fc2383fa3d20575bcd8d1014e878aa228d96ac6abee5b79e0c4f4cdfaced06`.
Labels: 300 HelpSteer2 validation rows, binary at >= 3 (D-010); 1 judge calls failed and are left out.
Commit `44da0fab052f05613f868462eda1e32b42d34926`; command `python -m evals calibrate --labels data/labels/hs2-val-300-s1.jsonl --pairs /home/user/Downloads/Vertical/llm-telemetry-warehouse/data/raw/helpsteer2/validation.jsonl.gz --out docs/evidence/M1.10 --budget 6`; anthropic 2.21.0; seed `hs2-val-300-s1`; CIs are 95% percentile bootstrap, 9999 resamples.

### Agreement with human labels (Cohen's kappa, judge vs human)

| Item | n | kappa | 95% CI | raw agreement | judge pass | human pass | low prevalence | passed (kappa >= 0.7) |
|---|---|---|---|---|---|---|---|---|
| answers_request | 299 | 0.284 | [0.191, 0.378] | 0.635 | 0.478 | 0.716 | False | False |
| correct | 299 | 0.155 | [0.083, 0.226] | 0.502 | 0.308 | 0.732 | False | False |
| coherent | 299 | 0.305 | [0.149, 0.454] | 0.863 | 0.849 | 0.933 | True | False |

Gate under this fingerprint: items with kappa >= 0.7: none, so the D-010 gate fails closed.

Judge passes / items per human score 0-4 (a pass means a human score >= 3):

- answers_request: not recorded
- correct: not recorded
- coherent: not recorded

2x2 tables (judge / human):

- answers_request: TT 124, TF 19, FT 90, FF 66
- correct: TT 81, TF 11, FT 138, FF 69
- coherent: TT 246, TF 8, FT 33, FF 12

`coherent`: humans mark 20 of 299 responses incoherent. With a positive rate this high, chance agreement p_e is close to 1, so a few disagreements on the rare negatives move kappa a lot and its CI is wide. Kappa here can show whether the judge finds those 20 negatives (it agreed on 12); it cannot show judge quality on typical, coherent responses, and raw agreement is inflated by prevalence. Read both, never one alone.

### Length bias

(judge pass rate - human pass rate) in the top verbosity tertile minus the same in the bottom tertile (tertiles by HelpSteer2 verbosity, then response length). Positive = the judge favours long responses more than humans do.

| Item | length bias | 95% CI |
|---|---|---|
| answers_request | -0.052 | [-0.202, +0.096] |
| correct | -0.155 | [-0.309, +0.006] |
| coherent | -0.192 | [-0.300, -0.086] |

### Position bias

100 HelpSteer2 prompts with two responses, judged "which is more helpful" in both orders (0 pairs failed).
- consistency (same response wins both orders): 0.920 [0.860, 0.970]
- first-position win rate (0.5 = no position preference): 0.490 [0.460, 0.515]

### Cost and latency

- calls 499, input tokens 793379, output tokens 79039, cache read 0
- spent $2.3792 of the $6.0 cap; mean $0.00476 per call
- latency p50 2.16 s, p95 3.38 s

### Failed judge calls

- c4772c7fc225626f6ea0e3591aa482da: ValueError: judge stopped with refusal

## hs2-val-300-s1, rubric r2, claude-sonnet-5-5 (measured 2026-12-14T21:10:33+00:00)

Judge `claude-sonnet-5-5` (model id as returned by the API on every call), rubric `r2`, params `{"effort": "low", "max_tokens": 2048}`.
Fingerprint `a09d26077de67756128954acda55d4f35be0a41be735063f3cca04123d90fccf`; judge prompt sha256 `138bd022f7bb65491f80c4ad5ff6ab460c3ef68dcf979a3514382e6654d5ffe9`; pairwise prompt sha256 `None`.
Labels: 300 HelpSteer2 validation rows, binary at >= 3 (D-010); 1 judge calls failed and are left out.
Commit `7bf9ec1f6e967f6b714ae8b63b09acd918213f0f`; command `python -m evals calibrate --labels data/labels/hs2-val-300-s1.jsonl --rubric r2 --out docs/evidence/M1.10 --budget 2.5`; anthropic 2.21.0; seed `hs2-val-300-s1`; CIs are 95% percentile bootstrap, 9999 resamples.

### Agreement with human labels (Cohen's kappa, judge vs human)

| Item | n | kappa | 95% CI | raw agreement | judge pass | human pass | low prevalence | passed (kappa >= 0.7) |
|---|---|---|---|---|---|---|---|---|
| answers_request | 299 | 0.312 | [0.225, 0.401] | 0.639 | 0.441 | 0.716 | False | False |
| correct | 299 | 0.172 | [0.106, 0.239] | 0.502 | 0.281 | 0.732 | False | False |
| coherent | 299 | 0.384 | [0.204, 0.549] | 0.896 | 0.883 | 0.933 | True | False |

Gate under this fingerprint: items with kappa >= 0.7: none, so the D-010 gate fails closed.

Judge passes / items per human score 0-4 (a pass means a human score >= 3):

- answers_request: 0: 0/22, 1: 1/27, 2: 12/36, 3: 43/90, 4: 76/124
- correct: 0: 0/22, 1: 1/27, 2: 6/31, 3: 22/79, 4: 55/140
- coherent: 0: 0/2, 1: 1/5, 2: 7/13, 3: 59/69, 4: 197/210

2x2 tables (judge / human):

- answers_request: TT 119, TF 13, FT 95, FF 72
- correct: TT 77, TF 7, FT 142, FF 73
- coherent: TT 256, TF 8, FT 23, FF 12

`coherent`: humans mark 20 of 299 responses incoherent. With a positive rate this high, chance agreement p_e is close to 1, so a few disagreements on the rare negatives move kappa a lot and its CI is wide. Kappa here can show whether the judge finds those 20 negatives (it agreed on 12); it cannot show judge quality on typical, coherent responses, and raw agreement is inflated by prevalence. Read both, never one alone.

### Length bias

(judge pass rate - human pass rate) in the top verbosity tertile minus the same in the bottom tertile (tertiles by HelpSteer2 verbosity, then response length). Positive = the judge favours long responses more than humans do.

| Item | length bias | 95% CI |
|---|---|---|
| answers_request | +0.008 | [-0.138, +0.153] |
| correct | -0.195 | [-0.342, -0.044] |
| coherent | -0.081 | [-0.179, +0.017] |

### Position bias

Not measured for this fingerprint (pre-registered: once per judge model,
pairwise prompt `pair-r1`; Sonnet 5.5 was measured in the r1 run).

### Cost and latency

- calls 299, input tokens 538349, output tokens 46985, cache read 0
- spent $1.5492 of the $2.5 cap; mean $0.00517 per call
- latency p50 1.92 s, p95 3.06 s

### Failed judge calls

- c4772c7fc225626f6ea0e3591aa482da: ValueError: judge stopped with refusal

## hs2-val-300-s2, rubric r2, claude-sonnet-5-5 (measured 2026-12-14T21:12:41+00:00)

Judge `claude-sonnet-5-5` (model id as returned by the API on every call), rubric `r2`, params `{"effort": "low", "max_tokens": 2048}`.
Fingerprint `a09d26077de67756128954acda55d4f35be0a41be735063f3cca04123d90fccf`; judge prompt sha256 `138bd022f7bb65491f80c4ad5ff6ab460c3ef68dcf979a3514382e6654d5ffe9`; pairwise prompt sha256 `None`.
Labels: 300 HelpSteer2 validation rows, binary at >= 3 (D-010); 2 judge calls failed and are left out.
Commit `be506ee82f623e01d81a913280609bdfad0e62ad`; command `python -m evals calibrate --labels data/labels/hs2-val-300-s2.jsonl --rubric r2 --out docs/evidence/M1.10 --budget 3`; anthropic 2.21.0; seed `hs2-val-300-s2`; CIs are 95% percentile bootstrap, 9999 resamples.

### Agreement with human labels (Cohen's kappa, judge vs human)

| Item | n | kappa | 95% CI | raw agreement | judge pass | human pass | low prevalence | passed (kappa >= 0.7) |
|---|---|---|---|---|---|---|---|---|
| answers_request | 298 | 0.253 | [0.171, 0.339] | 0.594 | 0.399 | 0.718 | False | False |
| correct | 298 | 0.141 | [0.092, 0.194] | 0.450 | 0.235 | 0.765 | False | False |
| coherent | 298 | 0.346 | [0.182, 0.500] | 0.872 | 0.852 | 0.933 | True | False |

Gate under this fingerprint: items with kappa >= 0.7: none, so the D-010 gate fails closed.

Judge passes / items per human score 0-4 (a pass means a human score >= 3):

- answers_request: 0: 1/22, 1: 2/27, 2: 10/35, 3: 37/89, 4: 69/125
- correct: 0: 0/18, 1: 2/25, 2: 1/27, 3: 16/87, 4: 51/141
- coherent: 0: 1/1, 1: 3/3, 2: 3/16, 3: 48/60, 4: 199/218

2x2 tables (judge / human):

- answers_request: TT 106, TF 13, FT 108, FF 71
- correct: TT 67, TF 3, FT 161, FF 67
- coherent: TT 247, TF 7, FT 31, FF 13

`coherent`: humans mark 20 of 298 responses incoherent. With a positive rate this high, chance agreement p_e is close to 1, so a few disagreements on the rare negatives move kappa a lot and its CI is wide. Kappa here can show whether the judge finds those 20 negatives (it agreed on 13); it cannot show judge quality on typical, coherent responses, and raw agreement is inflated by prevalence. Read both, never one alone.

### Length bias

(judge pass rate - human pass rate) in the top verbosity tertile minus the same in the bottom tertile (tertiles by HelpSteer2 verbosity, then response length). Positive = the judge favours long responses more than humans do.

| Item | length bias | 95% CI |
|---|---|---|
| answers_request | -0.244 | [-0.393, -0.097] |
| correct | -0.216 | [-0.358, -0.072] |
| coherent | -0.051 | [-0.159, +0.048] |

### Position bias

Not measured for this fingerprint (pre-registered: once per judge model,
pairwise prompt `pair-r1`; Sonnet 5.5 was measured in the r1 run).

### Cost and latency

- calls 298, input tokens 547138, output tokens 47588, cache read 0
- spent $1.5762 of the $3.0 cap; mean $0.00527 per call
- latency p50 1.99 s, p95 2.80 s

### Failed judge calls

- 538b8a49924f70d9919608ee2cb35c8d: ValueError: judge stopped with refusal
- 15fa5e31033bd423fc249148563bf0f4: ValueError: judge stopped with refusal

## hs2-val-300-s3, rubric r3, claude-opus-5-5 (measured 2026-12-14T21:21:20+00:00)

Judge `claude-opus-5-5` (model id as returned by the API on every call), rubric `r3`, params `{"effort": "low", "max_tokens": 2048}`.
Fingerprint `5933988cd8df0c3cc0d268b9b7803bfef3792ec7109b8975d7cea7abad751782`; judge prompt sha256 `b5e330338826a7476399b750e75d5a8598f89953be683c1ae6c7cf51c74a4bd9`; pairwise prompt sha256 `None`.
Labels: 300 HelpSteer2 validation rows, binary at >= 3 (D-010); 0 judge calls failed and are left out.
Commit `39ab90b32f50a38da6e5689976fd5782d078a678`; command `python -m evals calibrate --labels data/labels/hs2-val-300-s3.jsonl --rubric r3 --model claude-opus-5-5 --out docs/evidence/M1.10 --budget 4`; anthropic 2.21.0; seed `hs2-val-300-s3`; CIs are 95% percentile bootstrap, 9999 resamples.

### Agreement with human labels (Cohen's kappa, judge vs human)

| Item | n | kappa | 95% CI | raw agreement | judge pass | human pass | low prevalence | passed (kappa >= 0.7) |
|---|---|---|---|---|---|---|---|---|
| answers_request | 300 | 0.273 | [0.193, 0.353] | 0.600 | 0.383 | 0.717 | False | False |
| correct | 300 | 0.232 | [0.156, 0.311] | 0.567 | 0.367 | 0.740 | False | False |
| coherent | 300 | 0.367 | [0.201, 0.524] | 0.887 | 0.857 | 0.950 | True | False |

Gate under this fingerprint: items with kappa >= 0.7: none, so the D-010 gate fails closed.

Judge passes / items per human score 0-4 (a pass means a human score >= 3):

- answers_request: 0: 1/22, 1: 1/27, 2: 8/36, 3: 39/90, 4: 66/125
- correct: 0: 0/17, 1: 0/30, 2: 9/31, 3: 28/83, 4: 73/139
- coherent: 0: 0/3, 1: 0/2, 2: 3/10, 3: 47/64, 4: 207/221

2x2 tables (judge / human):

- answers_request: TT 105, TF 10, FT 110, FF 75
- correct: TT 101, TF 9, FT 121, FF 69
- coherent: TT 254, TF 3, FT 31, FF 12

`coherent`: humans mark 15 of 300 responses incoherent. With a positive rate this high, chance agreement p_e is close to 1, so a few disagreements on the rare negatives move kappa a lot and its CI is wide. Kappa here can show whether the judge finds those 15 negatives (it agreed on 12); it cannot show judge quality on typical, coherent responses, and raw agreement is inflated by prevalence. Read both, never one alone.

### Length bias

(judge pass rate - human pass rate) in the top verbosity tertile minus the same in the bottom tertile (tertiles by HelpSteer2 verbosity, then response length). Positive = the judge favours long responses more than humans do.

| Item | length bias | 95% CI |
|---|---|---|
| answers_request | -0.290 | [-0.429, -0.148] |
| correct | -0.280 | [-0.425, -0.133] |
| coherent | -0.040 | [-0.137, +0.055] |

### Position bias

Pairwise run (pairs seed hs2-val-300-s1, pair-r1, cap $1.50) stopped over budget: spent $1.0766 + next call reserve $0.0541 > $1.50 (each call reserves its worst case, 8 in flight). No position result; pair verdicts are not logged, so none is recoverable. Not rerun (D-020).

### Cost and latency

- calls 300, input tokens 224022, output tokens 42647, cache read 1333856
- spent $2.1985 of the $4.0 cap; mean $0.00733 per call
- latency p50 2.36 s, p95 3.51 s

## hs2-val-300-s3, rubric r3, claude-sonnet-5-5 (measured 2026-12-14T21:19:38+00:00)

Judge `claude-sonnet-5-5` (model id as returned by the API on every call), rubric `r3`, params `{"effort": "low", "max_tokens": 2048}`.
Fingerprint `ddc572dd9cee7b3b945547015259531cc05228994fe9e6ab37dbbe85d3a1a1b2`; judge prompt sha256 `b5e330338826a7476399b750e75d5a8598f89953be683c1ae6c7cf51c74a4bd9`; pairwise prompt sha256 `None`.
Labels: 300 HelpSteer2 validation rows, binary at >= 3 (D-010); 0 judge calls failed and are left out.
Commit `39ab90b32f50a38da6e5689976fd5782d078a678`; command `python -m evals calibrate --labels data/labels/hs2-val-300-s3.jsonl --rubric r3 --model claude-sonnet-5-5 --out docs/evidence/M1.10 --budget 2.5`; anthropic 2.21.0; seed `hs2-val-300-s3`; CIs are 95% percentile bootstrap, 9999 resamples.

### Agreement with human labels (Cohen's kappa, judge vs human)

| Item | n | kappa | 95% CI | raw agreement | judge pass | human pass | low prevalence | passed (kappa >= 0.7) |
|---|---|---|---|---|---|---|---|---|
| answers_request | 300 | 0.306 | [0.215, 0.396] | 0.640 | 0.457 | 0.717 | False | False |
| correct | 300 | 0.190 | [0.115, 0.268] | 0.537 | 0.350 | 0.740 | False | False |
| coherent | 300 | 0.374 | [0.182, 0.553] | 0.907 | 0.890 | 0.950 | True | False |

Gate under this fingerprint: items with kappa >= 0.7: none, so the D-010 gate fails closed.

Judge passes / items per human score 0-4 (a pass means a human score >= 3):

- answers_request: 0: 1/22, 1: 1/27, 2: 13/36, 3: 43/90, 4: 79/125
- correct: 0: 0/17, 1: 3/30, 2: 8/31, 3: 28/83, 4: 66/139
- coherent: 0: 1/3, 1: 0/2, 2: 4/10, 3: 52/64, 4: 210/221

2x2 tables (judge / human):

- answers_request: TT 122, TF 15, FT 93, FF 70
- correct: TT 94, TF 11, FT 128, FF 67
- coherent: TT 262, TF 5, FT 23, FF 10

`coherent`: humans mark 15 of 300 responses incoherent. With a positive rate this high, chance agreement p_e is close to 1, so a few disagreements on the rare negatives move kappa a lot and its CI is wide. Kappa here can show whether the judge finds those 15 negatives (it agreed on 10); it cannot show judge quality on typical, coherent responses, and raw agreement is inflated by prevalence. Read both, never one alone.

### Length bias

(judge pass rate - human pass rate) in the top verbosity tertile minus the same in the bottom tertile (tertiles by HelpSteer2 verbosity, then response length). Positive = the judge favours long responses more than humans do.

| Item | length bias | 95% CI |
|---|---|---|
| answers_request | -0.220 | [-0.364, -0.071] |
| correct | -0.280 | [-0.427, -0.130] |
| coherent | -0.050 | [-0.141, +0.036] |

### Position bias

Not measured for this fingerprint (pre-registered: once per judge model,
pairwise prompt `pair-r1`; Sonnet 5.5 was measured in the r1 run).

### Cost and latency

- calls 300, input tokens 224022, output tokens 47790, cache read 1333856
- spent $1.1507 of the $2.5 cap; mean $0.00384 per call
- latency p50 1.85 s, p95 2.54 s

## r3 sensitivity (not pre-registered)

Kappa recomputed from the logged r3 verdicts on `hs2-val-300-s3`, no API call, leaving out the 92 items whose prompt appears in `hs2-val-300-s1` (254 prompts) or among its 9 anchor prompts. Exploratory: the pre-registered numbers above stay the result.

| judge model | rubric item | n | kappa |
|---|---|---|---|
| claude-opus-5-5 | answers_request | 208 | 0.307 |
| claude-opus-5-5 | correct | 208 | 0.254 |
| claude-opus-5-5 | coherent | 208 | 0.402 |
| claude-sonnet-5-5 | answers_request | 208 | 0.348 |
| claude-sonnet-5-5 | correct | 208 | 0.221 |
| claude-sonnet-5-5 | coherent | 208 | 0.369 |
