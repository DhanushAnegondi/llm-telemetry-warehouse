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
  :55672 answer; otherwise it prints `CI SKIP integration: <reason>`, writes state `partial` and exits 1
  (`CI_ALLOW_PARTIAL=1`: exit 0, still `partial`). It writes `ci-result.json`
  (sha, dirty flag, steps, exit codes, seconds, counts; git-ignored).
- `make status` (`scripts/post_status.py`): posts `ci-result.json` for HEAD. It refuses a result
  for another commit or a dirty tree. `partial` is posted as `error` ("integration skipped: stack down"), never `success`.
  Token: `GITHUB_TOKEN` from the environment or `.env`.
  It needs a classic PAT with `repo:status`, or a fine-grained token with
  Commit statuses: write. 401, 403, 404 and 422 print one line, never the token.
- `.github/workflows/ci.yml` is `workflow_dispatch` only, for when the budget returns.
  Make `local-ci` (or the workflow's `check`) the required status in branch protection then.

Limits: the status is self-reported by the developer machine, not enforced; the hook can be
bypassed or not installed. Evidence: `docs/evidence/M2.2/`.

## Blast radius
- Changes the push gate: a failing or partial `make ci` blocks `git push` for anyone with hooks on.
- Adds the `local-ci` commit status; it is not a required check yet, so merges are not gated by it.
- `ci.yml` is dispatch-only and has no dev stack: `make ci` there ends `partial`, exit 1.
- No credentials beyond the existing `GITHUB_TOKEN`, used only by `post_status.py`; no product code.
- Rollback: `git config --unset core.hooksPath`, or `SKIP_LOCAL_CI=1` for one push.
