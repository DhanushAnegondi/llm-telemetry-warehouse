import logging

import psycopg
import pytest

from telemetry import monitor


class Session:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class Loop:
    def __init__(self, monkeypatch, connect_fails=0, pass_fails=0):
        self.connects, self.passes, self.sleeps = 0, 0, []
        self.connect_fails, self.pass_fails = connect_fails, pass_fails
        for key, value in {
            "PG_DSN": "postgresql://x/ltw",
            "LTW_PAYLOADS": "/nowhere",
            "LTW_AMQP_URL": "amqp://x",
            "LTW_RABBIT_API": "http://x",
            "RABBITMQ_DEFAULT_USER": "u",
            "RABBITMQ_DEFAULT_PASS": "p",
        }.items():
            monkeypatch.setenv(key, value)
        monkeypatch.setattr(psycopg, "connect", self.connect)
        monkeypatch.setattr(monitor, "read_broker", lambda *a: None)
        monkeypatch.setattr(monitor, "payload_oldest_at", lambda p: None)
        monkeypatch.setattr(monitor, "collect", self.collect)
        monkeypatch.setattr(monitor, "evaluate", lambda inputs, now: [])
        monkeypatch.setattr(monitor, "apply", lambda conn, findings, webhook: [])
        monkeypatch.setattr(monitor.time, "sleep", self.sleep)

    def connect(self, dsn, **kw):
        self.connects += 1
        if self.connects <= self.connect_fails:
            raise psycopg.OperationalError("connection refused")
        return Session()

    def collect(self, *a):
        self.passes += 1
        if self.passes <= self.pass_fails:
            raise psycopg.OperationalError("terminating connection due to administrator command")

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        if self.passes >= 2:
            raise KeyboardInterrupt


def test_a_postgres_outage_in_a_pass_is_logged_and_the_next_interval_runs_again(
    monkeypatch, caplog
):
    loop = Loop(monkeypatch, pass_fails=1)
    with caplog.at_level(logging.ERROR):
        assert monitor.main([]) == 0
    assert (loop.passes, loop.sleeps) == (2, [monitor.LOOP_S, monitor.LOOP_S])
    assert "terminating connection" in caplog.text


def test_a_postgres_that_is_down_at_start_is_retried_on_the_next_interval(monkeypatch, caplog):
    loop = Loop(monkeypatch, connect_fails=2)
    with caplog.at_level(logging.ERROR):
        assert monitor.main([]) == 0
    assert (loop.connects, loop.passes) == (4, 2)
    assert caplog.text.count("connection refused") == 2


def test_once_reports_a_failed_pass_with_a_non_zero_exit(monkeypatch):
    Loop(monkeypatch, pass_fails=1)
    assert monitor.main(["--once"]) == 1


def test_an_error_that_is_not_an_outage_still_ends_the_loop(monkeypatch):
    loop = Loop(monkeypatch)
    monkeypatch.setattr(monitor, "collect", lambda *a: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        monitor.main([])
    assert loop.sleeps == []
