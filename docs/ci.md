# Local CI

GitHub Actions budget is exhausted, so CI runs on this machine and reports to GitHub as the
commit status `local-ci`.

- `make hooks` once per clone: sets `core.hooksPath .githooks`.
- `git push` runs `.githooks/pre-push`: `make ci`, then posts the status for HEAD in the
  background (a new commit is not on GitHub until the push ends, so it retries on 422).
  A failing `make ci` blocks the push. `SKIP_LOCAL_CI=1 git push` bypasses it with a warning
  and posts nothing.
- `make ci` (`scripts/ci.py`): ruff format --check, ruff check, `tests/unit`, then
  `tests/integration` (minus `test_daily.py`, the Spark container) only if 127.0.0.1:55432 and
  :55672 answer; otherwise it prints `CI SKIP integration: <reason>`. It writes `ci-result.json`
  (sha, dirty flag, steps, exit codes, seconds, counts; git-ignored).
- `make status` (`scripts/post_status.py`): posts `ci-result.json` for HEAD. It refuses a result
  for another commit or a dirty tree. Token: `GITHUB_TOKEN` from the environment or `.env`.
  It needs a classic PAT with `repo:status`, or a fine-grained token with
  Commit statuses: write. 401, 403, 404 and 422 print one line, never the token.
- `.github/workflows/ci.yml` is `workflow_dispatch` only, for when the budget returns.
  Make `local-ci` (or the workflow's `check`) the required status in branch protection then.

Limits: the status is self-reported by the developer machine, not enforced; the hook can be
bypassed or not installed. Evidence: `docs/evidence/M2.2/`.
