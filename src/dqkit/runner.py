import argparse
import importlib.util
import inspect
import json
import os
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

SAMPLE_ROWS = 5
MAX_ROWS = 1000
SEVERITIES = ("warn", "error")


class Skip(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Check:
    id: str
    severity: Literal["warn", "error"]
    kind: Literal["sql", "py"]
    path: Path


@dataclass(frozen=True, slots=True)
class Outcome:
    check: Check
    status: Literal["pass", "fail", "error", "skip"]
    violations: int = 0
    note: str | None = None


def discover(checks_dir: Path) -> list[Check]:
    checks: dict[str, Check] = {}
    for path in sorted(Path(checks_dir).iterdir()):
        if path.suffix not in (".sql", ".py") or path.name.startswith("_"):
            continue
        check_id, _, severity = path.stem.rpartition(".")
        if not check_id or severity not in SEVERITIES:
            raise ValueError(f"{path.name}: expected <id>.<warn|error>{path.suffix}")
        if check_id in checks:
            raise ValueError(
                f"{path.name}: id {check_id} is already defined by {checks[check_id].path.name}"
            )
        checks[check_id] = Check(check_id, severity, path.suffix[1:], path)
    return list(checks.values())


def violating_rows(
    conn: psycopg.Connection, check: Check, day: date | None = None
) -> tuple[list[dict], int]:
    if check.kind == "sql":
        with conn.cursor(row_factory=dict_row) as cursor:
            rows = cursor.execute(check.path.read_text()).fetchall()
    else:
        spec = importlib.util.spec_from_file_location(f"dq_check_{check.id}", check.path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        takes_day = "day" in inspect.signature(module.check).parameters
        rows = module.check(conn, day) if takes_day else module.check(conn)
    return rows[:MAX_ROWS], len(rows)


def run(
    conn: psycopg.Connection, checks: Sequence[Check], run_id: UUID, day: date | None = None
) -> list[Outcome]:
    outcomes = []
    for check in checks:
        try:
            with conn.transaction(force_rollback=True):
                conn.execute("set local statement_timeout = '30s'")
                rows, total = violating_rows(conn, check, day)
        except Skip as skip:
            outcome, sample = Outcome(check, "skip", note=str(skip)), [{"skip": str(skip)}]
        except Exception as exc:  # noqa: BLE001
            note = f"{type(exc).__name__}: {exc}"
            outcome, sample = Outcome(check, "error", note=note), [{"error": note}]
        else:
            status = "fail" if total else "pass"
            outcome, sample = Outcome(check, status, total), rows[:SAMPLE_ROWS]
        conn.execute(
            "insert into ops.dq_result (run_id, check_id, ran_at, status, violations, sample)"
            " values (%s, %s, clock_timestamp(), %s, %s, %s)",
            (
                run_id,
                check.id,
                outcome.status,
                outcome.violations,
                Jsonb(sample, dumps=lambda o: json.dumps(o, default=str)) if sample else None,
            ),
        )
        outcomes.append(outcome)
    return outcomes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="dqkit")
    parser.add_argument("command", nargs="?", choices=["run"], default="run")
    parser.add_argument("--checks-dir", default=os.environ.get("DQ_CHECKS_DIR"))
    parser.add_argument("--only")
    parser.add_argument("--day", type=date.fromisoformat)
    parser.add_argument("--allow-skip", action="append", default=[])
    args = parser.parse_args(argv)
    if not args.checks_dir:
        parser.error("--checks-dir or DQ_CHECKS_DIR is required")
    try:
        checks = [c for c in discover(Path(args.checks_dir)) if args.only in (None, c.id)]
    except (ValueError, OSError) as exc:
        print(f"dqkit: {exc}")
        return 2
    if not checks:
        parser.error("no checks selected")
    if not os.environ.get("PG_DSN"):
        parser.error("PG_DSN is required")
    try:
        with psycopg.connect(os.environ["PG_DSN"], autocommit=True) as conn:
            outcomes = run(conn, checks, uuid4(), args.day)
    except psycopg.Error as exc:
        print(f"dqkit: {exc}")
        return 2
    for o in outcomes:
        print(" ".join([o.status, o.check.severity, o.check.id, str(o.violations)]), end="")
        print(f" {o.note}" if o.note else "")
    if any(o.status == "error" for o in outcomes):
        return 2
    blocking = [
        o
        for o in outcomes
        if o.check.severity == "error"
        and (o.status == "fail" or (o.status == "skip" and o.check.id not in args.allow_skip))
    ]
    return int(bool(blocking))
