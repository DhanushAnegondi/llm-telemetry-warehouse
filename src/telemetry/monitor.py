import argparse
import base64
import json
import logging
import os
import time
import urllib.request
from collections import defaultdict
from collections.abc import Collection, Iterator, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from obskit import (
    Alert,
    Result,
    band,
    lag,
    leak_hits,
    orphan_rate,
    payload_oldest_days,
    record,
    resolve,
    sink,
    vs_baseline,
)
from telemetry.rmq import BrokerUnavailable, Stream

log = logging.getLogger("monitor")

Severity = Literal["info", "warn", "page"]
SEVERITIES: tuple[Severity, ...] = ("info", "warn", "page")

STREAM = "otlp_spans"
LOOP_S = 60
WINDOW = timedelta(hours=1)
API_TIMEOUT_S = 5
ORPHAN_WARN_PCT = 0.1
ORPHAN_PAGE_PCT = 1.0
COST_MAX_INCREASE_PCT = 30.0
OUTPUT_P95_MAX_INCREASE_PCT = 50.0
LAG_MAX_S = 300.0
CLOSE_LAG_MAX_S = 600.0
MODELER_PASS_MAX_S = 30.0
PAYLOAD_MAX_DAYS = 21.0
PII_COUNTER = "lander_pii_hits"
NO_BASELINE = ("no baseline", "no band yet", "no commit yet")
COUNTERS: dict[str, tuple[Severity, str]] = {
    "attr_type_errors": ("warn", "lander"),
    "content_not_json": ("warn", "lander"),
    "span_conflicts": ("warn", "modeler"),
    "calls_without_usage": ("warn", "modeler"),
    "bad_usage_calls": ("warn", "modeler"),
}
RETIRED_CHECKS = {"orphan_rate", "stream_silent"}
SQL_DIR = Path(__file__).resolve().parents[2] / "sql" / "monitor"

Series = Sequence[tuple[str, date, Any, bool]]


@dataclass(frozen=True, slots=True)
class Broker:
    exists: bool
    tail: int
    unroutable: int


@dataclass(frozen=True, slots=True)
class Inputs:
    orphans: Sequence[tuple[str, int, int]]
    cost: Series
    output_p95: Sequence[tuple[str, date, float, float | None]]
    judge: Series
    committed_next: int
    last_commit_at: datetime | None
    counters: dict[str, float]
    close_lag_p95_s: Sequence[tuple[str, float]]
    modeler_pass_p95_s: float | None
    payload_oldest: datetime | None
    broker: Broker | None
    prev_broker: Broker | None


@dataclass(frozen=True, slots=True)
class Finding:
    result: Result
    severity: Severity
    owner: str


def _limit(check_id: str, subject: str, value: float, max_value: float) -> Result:
    ok = value <= max_value
    verdict = "within" if ok else "above"
    message = f"{check_id} {subject}: {value:g} {verdict} {max_value:g}"
    return Result(check_id, subject, value, max_value, ok, message)


def _dated(result: Result, day: date) -> Result:
    return replace(result, message=f"{result.message} (day {day})")


def _no_reading(check_id: str, subject: str) -> Result:
    return Result(
        check_id, subject, 0.0, 0.0, True, f"{check_id} {subject}: no baseline reading yet"
    )


def _latest_and_prior(rows: Series) -> list[tuple[str, date, Any, list[Any]]]:
    latest: dict[str, tuple[date, Any]] = {}
    prior: dict[str, list[Any]] = defaultdict(list)
    for key, day, value, is_latest in rows:
        if is_latest:
            latest[key] = (day, value)
        else:
            prior[key].append(value)
    return [(key, day, value, prior[key]) for key, (day, value) in sorted(latest.items())]


def _span_rate(result: Result) -> Result:
    message = result.message.replace("orphan_rate", "orphan_span_rate", 1)
    return replace(result, check_id="orphan_span_rate", message=message)


def _orphans(rows: Sequence[tuple[str, int, int]]) -> Iterator[Finding]:
    for source, orphans, spans in rows:
        page = _span_rate(orphan_rate(source, orphans, spans, ORPHAN_PAGE_PCT))
        if not page.ok:
            yield Finding(page, "page", "modeler")
        else:
            warn = _span_rate(orphan_rate(source, orphans, spans, ORPHAN_WARN_PCT))
            yield Finding(warn, "warn", "modeler")


def _against_prior(check_id: str, rows: Series, max_pct: float) -> Iterator[Finding]:
    for key, day, value, prior in _latest_and_prior(rows):
        result = vs_baseline(check_id, key, value, prior, max_pct)
        yield Finding(_dated(result, day), "warn", "modeler")


def _output_p95(rows: Sequence[tuple[str, date, float, float | None]]) -> Iterator[Finding]:
    for key, day, value, baseline in rows:
        prior = [] if baseline is None else [baseline]
        result = vs_baseline("output_tokens_p95", key, value, prior, OUTPUT_P95_MAX_INCREASE_PCT)
        yield Finding(_dated(result, day), "warn", "modeler")


def _judge(rows: Series) -> Iterator[Finding]:
    for key, day, (passes, total), history in _latest_and_prior(rows):
        yield Finding(_dated(band(key, passes, total, history), day), "warn", "evals")


def _unroutable(delta: float | None) -> Finding:
    check_id = "unroutable"
    result = (
        _no_reading(check_id, STREAM) if delta is None else _limit(check_id, STREAM, delta, 0.0)
    )
    return Finding(result, "page", "broker")


def _stream(inputs: Inputs, now: datetime) -> Iterator[Finding]:
    now_b, prev = inputs.broker, inputs.prev_broker
    if now_b is None:
        yield Finding(_limit("broker_unreachable", "rabbitmq", 1.0, 0.0), "page", "broker")
        return
    missing = 0.0 if now_b.exists else 1.0
    yield Finding(_limit("stream_missing", STREAM, missing, 0.0), "page", "broker")
    if not now_b.exists:
        return
    if inputs.last_commit_at is None:
        message = f"stream_lag_s {STREAM}: no commit yet"
        yield Finding(
            Result("stream_lag_s", STREAM, 0.0, LAG_MAX_S, True, message), "page", "lander"
        )
    else:
        backlog = now_b.tail - inputs.committed_next
        age_s = (now - inputs.last_commit_at).total_seconds()
        yield Finding(lag(STREAM, backlog, age_s, LAG_MAX_S), "page", "lander")
    if prev is None or not prev.exists:
        yield _unroutable(None)
    else:
        yield _unroutable(max(0, now_b.unroutable - prev.unroutable))


def _counters(counters: dict[str, float]) -> Iterator[Finding]:
    for name, (severity, owner) in COUNTERS.items():
        yield Finding(_limit(name, "ops.metric", counters.get(name, 0.0), 0.0), severity, owner)


def _modeler_pass(p95_s: float | None) -> Result:
    if p95_s is None:
        message = "modeler_pass_s ops.metric: no pass in window"
        return Result("modeler_pass_s", "ops.metric", 0.0, MODELER_PASS_MAX_S, False, message)
    return _limit("modeler_pass_s", "ops.metric", p95_s, MODELER_PASS_MAX_S)


def _close_lag(rows: Sequence[tuple[str, float]]) -> Iterator[Finding]:
    for source, p95_s in rows:
        yield Finding(
            _limit("trace_close_lag_p95_s", source, p95_s, CLOSE_LAG_MAX_S), "warn", "modeler"
        )


def evaluate(inputs: Inputs, now: datetime) -> list[Finding]:
    oldest_days = (
        0.0
        if inputs.payload_oldest is None
        else (now - inputs.payload_oldest).total_seconds() / 86400
    )
    return [
        *_orphans(inputs.orphans),
        *_against_prior("cost_vs_baseline", inputs.cost, COST_MAX_INCREASE_PCT),
        *_output_p95(inputs.output_p95),
        *_judge(inputs.judge),
        *_stream(inputs, now),
        *_counters(inputs.counters),
        Finding(leak_hits("lander", int(inputs.counters.get(PII_COUNTER, 0))), "page", "collector"),
        *_close_lag(inputs.close_lag_p95_s),
        Finding(_modeler_pass(inputs.modeler_pass_p95_s), "warn", "modeler"),
        Finding(payload_oldest_days("payloads", oldest_days, PAYLOAD_MAX_DAYS), "warn", "lander"),
    ]


def _key(r: Result, severity: Severity) -> str:
    return f"{r.check_id}:{r.subject}:{severity}"


def plan(
    findings: Sequence[Finding], open_keys: Collection[str] = ()
) -> tuple[list[Alert], list[str]]:
    alerts: list[Alert] = []
    resolved: list[str] = []
    for f in findings:
        r = f.result
        firing: Severity | None = None
        if not r.ok:
            firing = f.severity
        elif any(marker in r.message for marker in NO_BASELINE):
            firing = "info"
        if firing:
            alerts.append(Alert(r.check_id, r.subject, firing, f.owner, r.message, _key(r, firing)))
        resolved += [_key(r, s) for s in SEVERITIES if s != firing]
    current = {_key(f.result, s) for f in findings for s in SEVERITIES}
    return alerts, resolved + sorted(set(open_keys) - current)


def apply(conn, findings: Sequence[Finding], webhook_url: str | None) -> list[Alert]:
    check_ids = {f.result.check_id for f in findings} | RETIRED_CHECKS
    with conn.transaction():
        rows = conn.execute(_sql("open_alerts"), {"check_ids": sorted(check_ids)})
        alerts, resolved = plan(findings, {key for (key,) in rows})
        record(conn, [f.result for f in findings])
        for key in resolved:
            resolve(conn, key)
        inserted = [a for a in alerts if sink.alert(conn, a)]
    if webhook_url:
        for a in inserted:
            sink.notify(webhook_url, a)
    return inserted


def _sql(name: str) -> str:
    return (SQL_DIR / f"{name}.sql").read_text()


def _scalar(conn, name: str, params: dict[str, Any]) -> float | None:
    row = conn.execute(_sql(name), params).fetchone()
    return row[0]


def collect(
    conn,
    now: datetime,
    broker: Broker | None,
    prev_broker: Broker | None,
    payload_oldest: datetime | None,
) -> Inputs:
    since = {"since": now - WINDOW}
    next_offset, last_commit_at = conn.execute(_sql("stream_commit"), {"stream": STREAM}).fetchone()
    counters = dict(
        conn.execute(_sql("counters"), {**since, "names": [*COUNTERS, PII_COUNTER]}).fetchall()
    )
    judge = [
        (key, day, (passes, total), latest)
        for key, day, passes, total, latest in conn.execute(_sql("judge_band")).fetchall()
    ]
    return Inputs(
        orphans=conn.execute(_sql("orphan_rate")).fetchall(),
        cost=conn.execute(_sql("cost_daily")).fetchall(),
        output_p95=conn.execute(_sql("output_p95")).fetchall(),
        judge=judge,
        committed_next=next_offset,
        last_commit_at=last_commit_at,
        counters=counters,
        close_lag_p95_s=conn.execute(_sql("close_lag"), since).fetchall(),
        modeler_pass_p95_s=_scalar(conn, "modeler_pass", since),
        payload_oldest=payload_oldest,
        broker=broker,
        prev_broker=prev_broker,
    )


def payload_oldest_at(payloads: Path) -> datetime | None:
    mtimes = [p.stat().st_mtime for p in (payloads / "payloads").rglob("*.parquet")]
    return datetime.fromtimestamp(min(mtimes), UTC) if mtimes else None


def read_broker(amqp_url: str, api_url: str, user: str, password: str) -> Broker | None:
    if not api_url.startswith(("http://", "https://")):
        raise ValueError("LTW_RABBIT_API must be an http(s) URL")
    token = base64.b64encode(f"{user}:{password}".encode()).decode()
    req = urllib.request.Request(  # noqa: S310
        f"{api_url.rstrip('/')}/api/overview", headers={"Authorization": f"Basic {token}"}
    )
    try:
        with urllib.request.urlopen(req, timeout=API_TIMEOUT_S) as resp:  # noqa: S310
            stats = json.load(resp).get("message_stats", {})
        stream = Stream(amqp_url)
        try:
            exists = stream.exists(STREAM)
            tail = stream.tail_offset(STREAM) if exists else 0
        finally:
            stream.close()
    except (OSError, ValueError, BrokerUnavailable) as exc:
        log.warning("broker not readable: %s", type(exc).__name__)
        return None
    unroutable = stats.get("drop_unroutable", 0) + stats.get("return_unroutable", 0)
    return Broker(exists, tail, unroutable)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="python -m telemetry monitor")
    ap.add_argument("--once", action="store_true")
    args = ap.parse_args(argv)

    import psycopg

    env = os.environ
    payloads = Path(env["LTW_PAYLOADS"])
    webhook = env.get("ALERT_WEBHOOK_URL") or None
    prev: Broker | None = None
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("pika").setLevel(logging.WARNING)
    try:
        while True:
            try:
                with psycopg.connect(env["PG_DSN"], autocommit=True) as conn:
                    now = datetime.now(UTC)
                    broker = read_broker(
                        env["LTW_AMQP_URL"],
                        env["LTW_RABBIT_API"],
                        env["RABBITMQ_DEFAULT_USER"],
                        env["RABBITMQ_DEFAULT_PASS"],
                    )
                    inputs = collect(conn, now, broker, prev, payload_oldest_at(payloads))
                    findings = evaluate(inputs, now)
                    alerts = apply(conn, findings, webhook)
                    print(f"monitor checks={len(findings)} alerts_new={len(alerts)}", flush=True)
                    prev = broker
            except psycopg.OperationalError as exc:
                log.error("monitor pass failed, next try in %s s: %s", LOOP_S, exc)
                if args.once:
                    return 1
            else:
                if args.once:
                    return 0
            time.sleep(LOOP_S)
    except KeyboardInterrupt:
        return 0
