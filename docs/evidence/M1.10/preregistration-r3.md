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
