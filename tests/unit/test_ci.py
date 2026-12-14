import json

import pytest
from scripts import ci
from scripts import post_status as ps

OK = ["echo", "3 passed"]


def run_ci(monkeypatch, tmp_path, allow=None, unit=OK):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(ci, "STEPS", [("unit", unit), ("integration", OK)])
    monkeypatch.setattr(ci, "down_ports", lambda: ["postgres 127.0.0.1:55432"])
    monkeypatch.delenv("CI_ALLOW_PARTIAL", raising=False)
    if allow:
        monkeypatch.setenv("CI_ALLOW_PARTIAL", allow)
    with pytest.raises(SystemExit) as e:
        ci.main()
    return e.value.code, json.loads((tmp_path / "ci-result.json").read_text())


def test_skipped_integration_fails_the_run(monkeypatch, tmp_path):
    code, result = run_ci(monkeypatch, tmp_path)
    assert code == 1
    assert result["state"] == "partial"


def test_allow_partial_exits_zero_but_stays_partial(monkeypatch, tmp_path):
    code, result = run_ci(monkeypatch, tmp_path, allow="1")
    assert code == 0
    assert result["state"] == "partial"


def test_partial_is_posted_as_error_never_success():
    state, desc = ps.status_of({"state": "partial", "steps": []})
    assert (state, desc) == ("error", "integration skipped: stack down")


def test_success_and_failure_pass_through():
    steps = [{"name": "unit", "exit": 0, "passed": 2, "failed": 0, "skipped": 0}]
    assert ps.status_of({"state": "success", "steps": steps}) == ("success", "unit 2 passed")
    assert ps.status_of({"state": "failure", "steps": steps})[0] == "failure"


def test_failing_unit_step_is_failure_and_stops(monkeypatch, tmp_path):
    code, result = run_ci(monkeypatch, tmp_path, unit=["false"])
    assert code == 1
    assert result["state"] == "failure"
    assert [s["name"] for s in result["steps"]] == ["unit"]


def test_zero_tests_passed_is_a_failure(monkeypatch, tmp_path):
    code, result = run_ci(monkeypatch, tmp_path, unit=["echo", "no tests ran"])
    assert code == 1
    assert result["state"] == "failure"
    assert result["steps"][0]["reason"] == "0 tests passed"
