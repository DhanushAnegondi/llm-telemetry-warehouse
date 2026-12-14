import json
import urllib.error

import pytest
from scripts import post_status as ps

TOKEN = "ghp_SECRETSECRET"
RESULT = {
    "state": "success",
    "sha": "a" * 40,
    "steps": [
        {"name": "unit", "exit": 0, "passed": 412, "failed": 0, "skipped": 3},
        {"name": "integration", "exit": 0, "passed": 30, "failed": 0, "skipped": 0},
    ],
}


def http_error(code):
    return urllib.error.HTTPError("https://api.github.com/x", code, "m", {}, None)


def test_token_from_env_wins_over_file(tmp_path):
    f = tmp_path / ".env"
    f.write_text("OTHER=1\nGITHUB_TOKEN=from_file\n")
    assert ps.load_token({"GITHUB_TOKEN": "from_env"}, f) == "from_env"
    assert ps.load_token({}, f) == "from_file"
    assert ps.load_token({}, tmp_path / "missing") is None


def test_build_request_shape():
    req = ps.build_request("o/r", "a" * 40, TOKEN, "success", "unit 412 passed")
    assert req.full_url == f"https://api.github.com/repos/o/r/statuses/{'a' * 40}"
    assert req.get_method() == "POST"
    assert req.get_header("Authorization") == f"Bearer {TOKEN}"
    assert json.loads(req.data) == {
        "state": "success",
        "context": "local-ci",
        "description": "unit 412 passed",
    }


def test_description_counts_and_cap():
    assert ps.describe(RESULT) == "unit 412 passed 3 skipped; integration 30 passed"
    long = {"steps": [{"name": "x" * 200, "exit": 0, "passed": 1, "failed": 0, "skipped": 0}]}
    assert len(ps.describe(long)) <= 140


@pytest.mark.parametrize("code", [401, 403, 404, 422])
def test_http_errors_exit_cleanly_without_token(code):
    def send(req, timeout):
        raise http_error(code)

    req = ps.build_request("o/r", "a" * 40, TOKEN, "success", "d")
    with pytest.raises(ps.StatusError) as e:
        ps.post(req, send=send)
    assert str(code) in str(e.value)
    assert TOKEN not in str(e.value)


def test_post_ok_returns_none():
    class Resp:
        status = 201

    req = ps.build_request("o/r", "a" * 40, TOKEN, "success", "d")
    assert ps.post(req, send=lambda r, timeout: Resp()) is None
