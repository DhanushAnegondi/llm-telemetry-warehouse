import argparse
import base64
import json
import logging
import os
import time
import urllib.request
from collections import defaultdict
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from obskit import (
    Alert,
    Result,
    alert,
    band,
    lag,
    orphan_rate,
    payload_oldest_days,
    record,
    resolve,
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
NO_BASELINE = ("no baseline", "no band yet")
COUNTERS: dict[str, tuple[Severity, str]] = {
    "lander_pii_hits": ("page", "collector"),
    "attr_type_errors": ("warn", "lander"),
    "content_not_json": ("warn", "lander"),
    "span_conflicts": ("warn", "modeler"),
    "calls_without_usage": ("warn", "modeler"),
}
SQL_DIR = Path(__file__).resolve().parents[2] / "sql" / "monitor"

Series = Sequence[tuple[str, date, Any, bool]]


@dataclass(frozen=True, slots=True)
class Broker:
    exists: bool
    tail: int
    published: int
    unroutable: int


@dataclass(frozen=True, slots=True)
class Inputs:
    orphans: Sequence[tuple[str, int, int]]
    cost: Series
    output_p95: Series
    judge: Series
    committed_next: int
    last_commit_at: datetime | None
    counters: dict[str, float]
    close_lag_p95_s: float | None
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


def _orphans(rows: Sequence[tuple[str, int, int]]) -> Iterator[Finding]:
    for source, orphans, spans in rows:
        page = orphan_rate(source, orphans, spans, ORPHAN_PAGE_PCT)
        if not page.ok:
            yield Finding(page, "page", "modeler")
        else:
            yield Finding(orphan_rate(source, orphans, spans, ORPHAN_WARN_PCT), "warn", "modeler")


def _against_prior(check_id: str, rows: Series, max_pct: float) -> Iterator[Finding]:
    for key, day, value, prior in _latest_and_prior(rows):
        result = vs_baseline(check_id, f"{key}@{day}", value, prior, max_pct)
        yield Finding(result, "warn", "modeler")


def _judge(rows: Series) -> Iterator[Finding]:
    for key, day, (passes, total), history in _latest_and_prior(rows):
        yield Finding(band(f"{key}@{day}", passes, total, history), "warn", "evals")


def _rise(check_id: str, delta: float | None) -> Finding:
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
    backlog = now_b.tail - inputs.committed_next
    age_s = None if inputs.last_commit_at is None else (now - inputs.last_commit_at).total_seconds()
    yield Finding(lag(STREAM, backlog, age_s, LAG_MAX_S), "page", "lander")
    if prev is None or not prev.exists:
        yield _rise("unroutable", None)
        yield _rise("stream_silent", None)
        return
    yield _rise("unroutable", max(0, now_b.unroutable - prev.unroutable))
    sent = max(0, now_b.published - prev.published)
    yield _rise("stream_silent", float(sent) if now_b.tail <= prev.tail else 0.0)


def _counters(counters: dict[str, float]) -> Iterator[Finding]:
    for name, (severity, owner) in COUNTERS.items():
        yield Finding(_limit(name, "ops.metric", counters.get(name, 0.0), 0.0), severity, owner)


def evaluate(inputs: Inputs, now: datetime) -> list[Finding]:
    oldest_days = (
        0.0
        if inputs.payload_oldest is None
        else (now - inputs.payload_oldest).total_seconds() / 86400
    )
    return [
        *_orphans(inputs.orphans),
        *_against_prior("cost_vs_baseline", inputs.cost, COST_MAX_INCREASE_PCT),
        *_against_prior("output_tokens_p95", inputs.output_p95, OUTPUT_P95_MAX_INCREASE_PCT),
        *_judge(inputs.judge),
        *_stream(inputs, now),
        *_counters(inputs.counters),
        Finding(
            _limit(
                "trace_close_lag_p95_s",
                "mart.trace",
                inputs.close_lag_p95_s or 0.0,
                CLOSE_LAG_MAX_S,
            ),
            "warn",
            "modeler",
        ),
        Finding(
            _limit(
                "modeler_pass_s", "ops.metric", inputs.modeler_pass_p95_s or 0.0, MODELER_PASS_MAX_S
            ),
            "warn",
            "modeler",
        ),
        Finding(payload_oldest_days("payloads", oldest_days, PAYLOAD_MAX_DAYS), "warn", "lander"),
    ]


def _key(r: Result, severity: Severity) -> str:
    return f"{r.check_id}:{r.subject}:{severity}"


def plan(findings: Sequence[Finding]) -> tuple[list[Alert], list[str]]:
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
    return alerts, resolved


def apply(conn, findings: Sequence[Finding], webhook_url: str | None) -> list[Alert]:
    alerts, resolved = plan(findings)
    with conn.transaction():
        record(conn, [f.result for f in findings])
        for key in resolved:
            resolve(conn, key)
        return [a for a in alerts if alert(conn, a, webhook_url)]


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
    counters = dict(conn.execute(_sql("counters"), {**since, "names": list(COUNTERS)}).fetchall())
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
        close_lag_p95_s=_scalar(conn, "close_lag", since),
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
    return Broker(exists, tail, stats.get("publish", 0), unroutable)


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
        with psycopg.connect(env["PG_DSN"], autocommit=True) as conn:
            while True:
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
                if args.once:
                    return 0
                time.sleep(LOOP_S)
    except KeyboardInterrupt:
        return 0
