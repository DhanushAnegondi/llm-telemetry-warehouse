# M3.1 live run: summary

Run: February 2024 WildChat replay at 2000x plus 150 live agent calls, on a reset dev stack (rerun r2,
2026-12-14/15). Each row links to the file with the commands and verbatim output.

| Step | Result | Numbers | File |
|---|---|---|---|
| Replay and live agent | PASS | 89,336 turns sent, 0 dropped, 0 export failures; 150 agent traces, $0.0377 | 02, 03 |
| Close and ledger | PASS | 89,336 traffic and 150 assistant traces; ledger gap 0, dead letters 0, PII hits 0 | 04 |
| Invoice oracle | PASS | $3,206.6387085 over 89,336 calls; difference 0 per model in traces and in hourly totals | 04 |
| Daily and parity | PASS | 29 February days and the assistant day; 0 of 2,416 groups differ | 05 |
| Data quality | PASS | 18 of 19 error and warn checks pass; `landing_orphans` warns on 52 drill files (below) | 06, 10 |
| Drills | PASS 5 of 5 | late_child 5/5, price 5/5, pg_down 5/5, lander_crash 8/8, rmq_restart 5/5 | 07, 07b |
| Eval gate (informational) | fail closed | no item is gated; planted `answers_request` -0.141, noop 0.000 | 08 |
| SLOs | PASS 5 of 5 | freshness p95 232 s, panel p95 81 ms, 0 duplicate spans, invoice difference 0% | 09 |

## Misses and findings

- **Gate cost.** A fresh gate run costs $18.62 against the $15 design guard. Items carry the whole
  conversation: mean 5,812 input tokens against the 450 planned. The judge is about 90% of the cost.
- **Noop control.** With no prompt change, `correct` moved -0.032 [-0.057, -0.008]. The D-010 rule
  would fail that if `correct` were gated. The bootstrap interval resamples items only; it does not
  cover generation variance. `correct` (kappa 0.190) stays ungated.
- **Drill defects found by this run, fixed and rerun:** late_child read the wrong source, price could
  not get the modeler lock, the replay drills connected before Postgres was ready, lander_crash killed
  outside the write window, and the monitor exited on a Postgres outage.
- **Landing orphans.** 26 span and 26 payload files on 2024-03-06, 03-10 and 03-11, the days the
  crash drills ran. These are the files the kill left on purpose; the drills check that the warning
  lists them. February has none.

Anthropic spend for the rerun: gate $22.84, noop gate $7.65, live agent $0.04; total $30.54.
