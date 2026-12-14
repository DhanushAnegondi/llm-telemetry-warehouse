# Local CI

GitHub Actions budget is exhausted, so CI runs on this machine and reports to GitHub as the
commit status `local-ci`.

- `make hooks` once per clone: sets `core.hooksPath .githooks`.
- `git push` runs `.githooks/pre-push` on each pushed ref. A branch push whose sha is HEAD runs
  `make ci`, then posts the status for that sha in the background (a new commit is not on GitHub
  until the push ends, so it retries on HTTP 422 only). A branch push of another sha is blocked
  (CI tests HEAD). Tag pushes and branch deletes skip CI and the status with a printed line.
  A failing `make ci` blocks the push. `SKIP_LOCAL_CI=1 git push` bypasses it with a warning
  and posts nothing.
- `make ci` (`scripts/ci.py`): ruff format --check, ruff check, `tests/unit`, then
  `tests/integration` (minus `test_daily.py`, the Spark container) only if 127.0.0.1:55432 and
  :55672 answer; otherwise it prints `CI SKIP integration: <reason>`, writes state
  `partial` and exits 1 (`CI_ALLOW_PARTIAL=1`: exit 0, still `partial`). It writes `ci-result.json`
  (sha, dirty flag, steps, exit codes, seconds, counts; git-ignored).
- `make status` (`scripts/post_status.py`): posts `ci-result.json` for HEAD. It refuses a result
  for another commit or a dirty tree. `partial` is posted as `error`
  ("integration skipped: stack down"), never `success`.
  Token: `GITHUB_TOKEN` from the environment or `.env`.
  It needs a classic PAT with `repo:status`, or a fine-grained token with
  Commit statuses: write. 401, 403, 404 and 422 print one line, never the token.
- `.github/workflows/ci.yml` is `workflow_dispatch` only, for when the budget returns.
  `local-ci` is not a required check: branch protection was not inspected or changed.

Limits: the status is self-reported by the developer machine, not enforced; the hook can be
bypassed or not installed. Evidence: `docs/evidence/M2.2/`.

## Statuses the hook can post (context `local-ci`)
| ci-result state | Posted | Hook |
|---|---|---|
| success | `success`, counts | push continues |
| failure (a step failed, or ran 0 tests) | none | push blocked |
| partial (stack down) | none, push blocked; with `CI_ALLOW_PARTIAL=1` `error` | push continues |
| bypass, tag push, branch delete | none: the last status on the commit stands | push continues |
`pending` is never posted. A failed run posts nothing; `make status` posts `failure` by hand.

## Blast radius
Safe because: this only adds a local git hook and a commit status. It changes no product code,
no deployed environment and no credential scope, and one command removes it
(`git config --unset core.hooksPath`).

Proof level: exercised locally. `make ci` passed on the real dev stack (unit and 155 integration
tests); hook probes (blocked, bypass, tag, delete); unit tests with a fake HTTP layer. Not
proven: a status visible on GitHub (the token lacks Commit statuses: write), a workflow run,
branch protection.

| Risk | Likelihood | Cost |
|---|---|---|
| Every branch push needs the dev stack up, else blocked (`partial`) | high | start the stack, or `CI_ALLOW_PARTIAL=1` |
| About 45 s added to each branch push (unit about 9 s, integration about 35 s) | certain | waiting |
| Tag and delete pushes get no CI and no status | certain | none; a line is printed |
| Status is for HEAD: pushing another sha is blocked | medium | check it out first |
| Integration tests write to the dev stack; cleanup not audited | low | stale dev rows |
| Token is read from `.env` and sent only to api.github.com | low | token never printed (tested) |

Cleared: no product code or migration; no deploy; no push by the scripts; token never in
output or a container; `ci.yml` is dispatch-only; no branch-protection change.

Before you merge: `make hooks`; `make ci` exits 0 on a clean tree with the stack up; give the
token Commit statuses: write, run `make status` on a pushed commit and read the status back
from GitHub. Until then do not make `local-ci` required.
