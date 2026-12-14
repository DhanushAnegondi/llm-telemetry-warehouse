import os
from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo

ADMIN_DSN = "postgresql://{u}:{p}@127.0.0.1:55432/ltw".format(
    u=os.environ.get("POSTGRES_USER") or "ltw_admin",
    p=os.environ.get("POSTGRES_PASSWORD") or "ltw_dev_admin",
)
MIGRATIONS = sorted((Path(__file__).parents[3] / "sql/migrations").glob("000[12]_*.sql"))


@pytest.fixture
def scratch_dsn() -> Iterator[str]:
    name = f"t_{uuid4().hex[:10]}"
    with psycopg.connect(ADMIN_DSN, autocommit=True, connect_timeout=3) as admin:
        admin.execute(sql.SQL("create database {}").format(sql.Identifier(name)))
        try:
            dsn = make_conninfo(ADMIN_DSN, dbname=name)
            with psycopg.connect(dsn) as conn:
                for migration in MIGRATIONS:
                    conn.execute(migration.read_text())
            yield dsn
        finally:
            admin.execute(sql.SQL("drop database {} with (force)").format(sql.Identifier(name)))


@pytest.fixture
def pg(scratch_dsn: str) -> Iterator[psycopg.Connection]:
    with psycopg.connect(scratch_dsn, autocommit=True) as conn:
        yield conn


@pytest.fixture
def pg_tx(scratch_dsn: str) -> Iterator[psycopg.Connection]:
    with psycopg.connect(scratch_dsn) as conn:
        yield conn
