import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DB = "ltw_migtest"

pytestmark = pytest.mark.integration


def psql(sql):
    cmd = ["docker", "exec", "ltw-postgres", "psql", "-X", "-U", "ltw_admin", "-d", "postgres"]
    subprocess.run([*cmd, "-c", sql], check=True, capture_output=True)


def migrate(directory):
    env = {
        "PATH": "/usr/bin:/bin:/usr/local/bin",
        "MIGRATIONS_DIR": str(directory),
        "MIGRATE_DB": DB,
    }
    return subprocess.run(
        ["bash", "docker/migrate.sh"], cwd=ROOT, env=env, capture_output=True, text=True
    )


@pytest.fixture
def scratch_db():
    psql(f"drop database if exists {DB}")
    psql(f"create database {DB}")
    yield
    psql(f"drop database if exists {DB}")


def test_an_edited_applied_file_fails_the_run_and_is_named(scratch_db, tmp_path):
    migration = tmp_path / "0001_a.sql"
    migration.write_text("create table t (i int);\n")
    first = migrate(tmp_path)
    assert (first.returncode, first.stdout.strip()) == (0, "applied 1")
    again = migrate(tmp_path)
    assert (again.returncode, again.stdout.strip()) == (0, "applied 0")
    migration.write_text("create table t (i bigint);\n")
    edited = migrate(tmp_path)
    assert edited.returncode != 0
    assert "0001_a.sql" in edited.stderr
