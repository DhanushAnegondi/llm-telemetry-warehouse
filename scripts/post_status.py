"""Post the local-ci result (ci-result.json) as a GitHub commit status for HEAD.

The token comes from GITHUB_TOKEN in the environment or .env. It is only ever sent in the
Authorization header; no message here includes it.
"""

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

CONTEXT = "local-ci"
API = "https://api.github.com"
HINTS = {
    401: "token rejected (expired or wrong)",
    403: "token lacks the commit-status write permission",
    404: "repo or commit not found, or the token cannot see the repo",
    422: "GitHub does not have this commit yet (push first)",
}


class StatusError(Exception):
    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


def load_token(env, env_file):
    if env.get("GITHUB_TOKEN"):
        return env["GITHUB_TOKEN"]
    try:
        lines = Path(env_file).read_text().splitlines()
    except FileNotFoundError:
        return None
    for line in lines:
        key, _, value = line.partition("=")
        if key.strip() == "GITHUB_TOKEN" and value.strip():
            return value.strip().strip("\"'")
    return None


def build_request(repo, sha, token, state, description):
    body = {"state": state, "context": CONTEXT, "description": description}
    return urllib.request.Request(
        f"{API}/repos/{repo}/statuses/{sha}",
        data=json.dumps(body).encode(),
        method="POST",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
        },
    )


def post(req, send=urllib.request.urlopen):
    try:
        send(req, timeout=15)
    except urllib.error.HTTPError as e:
        raise StatusError(
            f"GitHub returned {e.code}: {HINTS.get(e.code, 'unexpected')}", e.code
        ) from None
    except OSError as e:
        raise StatusError(f"GitHub unreachable: {type(e).__name__}") from None


def describe(result):
    parts = []
    for s in result["steps"]:
        if s.get("status") == "skipped":
            parts.append(f"{s['name']} skipped")
            continue
        text = f"{s['name']} {s.get('passed', 0)} passed"
        if s.get("failed"):
            text += f" {s['failed']} failed"
        elif s.get("exit"):
            text += f" exit {s['exit']}"
        if s.get("skipped"):
            text += f" {s['skipped']} skipped"
        parts.append(text)
    return "; ".join(parts)[:140]


def status_of(result):
    """Map a ci-result state to (GitHub state, description); partial is never success."""
    if result["state"] == "partial":
        return "error", "integration skipped: stack down"
    return result["state"], describe(result)


def git(*args):
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout.strip()


def repo_slug():
    url = git("remote", "get-url", "origin")
    return url.removesuffix(".git").split("github.com")[1].lstrip(":/")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--result", default="ci-result.json")
    ap.add_argument("--retry-422", type=int, default=0, help="retries, 4 s apart, until pushed")
    args = ap.parse_args(argv)
    token = load_token(os.environ, ".env")
    if not token:
        sys.exit("post_status: GITHUB_TOKEN not set in the environment or .env")
    result = json.loads(Path(args.result).read_text())
    sha = git("rev-parse", "HEAD")
    if result["sha"] != sha or result["dirty"]:
        sys.exit("post_status: ci-result.json is not for a clean HEAD; run make ci again")
    state, description = status_of(result)
    req = build_request(repo_slug(), sha, token, state, description)
    for attempt in range(args.retry_422 + 1):
        try:
            post(req)
            break
        except StatusError as e:
            if e.code != 422 or attempt == args.retry_422:
                sys.exit(f"post_status: {e}")
            time.sleep(4)
    print(f"post_status: {CONTEXT} {state} posted for {sha[:7]}")


if __name__ == "__main__":
    main()
