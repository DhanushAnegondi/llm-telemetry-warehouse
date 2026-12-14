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
