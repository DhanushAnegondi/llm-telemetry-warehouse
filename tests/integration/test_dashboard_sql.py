import json
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DB = "ltw_dashtest"
WINDOW = ("2024-02-17T00:00:00Z", "2024-02-19T00:00:00Z")
MACRO = re.compile(r"\$__timeFilter\(([\w.]+)\)")
ALLOWED = {
    "mart.trace",
    "mart.cost_hourly",
    "mart.cost_daily",
    "eval.judgment",
    "eval.run",
    "ops.alert",
    "ops.metric",
}
TITLES = {
    *(
        f"Cost per {dim} ({grain})"
        for dim in ("feature", "tenant", "model", "prompt_version")
        for grain in ("hourly", "daily")
    ),
    "Cost per conversation (top 50)",
    "Output tokens p95 per prompt_version",
    "Orphan span rate per source",
    "Judge pass rate per rubric item (Wilson 95% band)",
    "Alerts",
}

pytestmark = pytest.mark.integration


def panel_sql():
    found = {}
    for path in sorted((ROOT / "grafana" / "dashboards").glob("*.json")):
        for panel in json.loads(path.read_text())["panels"]:
            for target in panel.get("targets", []):
                found[panel["title"]] = target["rawSql"]
    return found


def sql_of(title):
    found = panel_sql()
    assert title in found, f"no panel titled {title!r}; have {sorted(found)}"
    return found[title]


def concrete(sql):
    low, high = WINDOW
    return MACRO.sub(lambda m: f"{m[1]} >= '{low}' and {m[1]} < '{high}'", sql)


def psql(db, script):
    cmd = ["docker", "exec", "-i", "ltw-postgres", "psql", "-X", "-q", "-tA", "-F", "|"]
    cmd += ["-v", "ON_ERROR_STOP=1", "-U", "ltw_admin", "-d", db]
    done = subprocess.run(cmd, input=script, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return [line.split("|") for line in done.stdout.splitlines() if line]


def as_reader(sql):
    return psql(DB, f"set timezone = 'UTC';\nset role ltw_reader;\n{concrete(sql)};\n")


SEED = Path(__file__).with_name("dashboard_seed.sql").read_text()


@pytest.fixture(scope="module")
def scratch_db():
    admin = "postgres"
    psql(admin, f"drop database if exists {DB};\ncreate database {DB};")
    env = {
        "PATH": "/usr/bin:/bin:/usr/local/bin",
        "MIGRATIONS_DIR": str(ROOT / "sql" / "migrations"),
        "MIGRATE_DB": DB,
    }
    done = subprocess.run(
        ["bash", "docker/migrate.sh"], cwd=ROOT, env=env, capture_output=True, text=True
    )
    assert done.returncode == 0, done.stderr
    psql(DB, SEED)
    yield
    psql(admin, f"drop database if exists {DB};")


def test_the_dashboard_has_exactly_the_planned_panels():
    assert set(panel_sql()) == TITLES


def test_every_panel_reads_only_granted_relations_and_never_the_rationale():
    for title, sql in panel_sql().items():
        relations = set(re.findall(r"\b(?:from|join)\s+([a-z_]+\.[a-z_]+)", sql))
        assert relations <= ALLOWED, title
        assert "rationale" not in sql, title
        assert "$__timeFilter(" in sql, title
        keywords = re.sub(r"'[^']*'", "", MACRO.sub("", sql))
        assert keywords == keywords.lower(), title


def test_judge_panel_groups_by_judge_fingerprint():
    sql = sql_of("Judge pass rate per rubric item (Wilson 95% band)")
    assert re.search(r"group by[^)]*judge_fingerprint", sql)


def test_the_datasource_connects_as_the_reader_role():
    text = (ROOT / "grafana/provisioning/datasources/postgres.yaml").read_text()
    assert "user: ltw_reader" in text


def test_every_panel_sql_runs_as_the_reader_role(scratch_db):
    for title, sql in panel_sql().items():
        as_reader(sql)
        assert title


def test_cost_per_feature_hourly_sums_tenants_and_drops_rows_outside_the_window(scratch_db):
    rows = as_reader(sql_of("Cost per feature (hourly)"))
    assert rows == [
        ["2024-02-17 05:00:00+00", "chat", "0.75"],
        ["2024-02-17 05:00:00+00", "code", "0.1"],
        ["2024-02-17 06:00:00+00", "chat", "1"],
    ]


def test_output_tokens_p95_interpolates_and_skips_zero_call_traces(scratch_db):
    rows = as_reader(sql_of("Output tokens p95 per prompt_version"))
    assert rows == [
        ["2024-02-17 00:00:00+00", "v1", "48"],
        ["2024-02-17 00:00:00+00", "v2", "100"],
    ]


def test_judge_band_is_wilson_per_fingerprint_over_done_runs_only(scratch_db):
    rows = as_reader(sql_of("Judge pass rate per rubric item (Wilson 95% band)"))
    got = {r[1]: [float(v) for v in r[2:]] for r in rows}
    assert sorted(got) == ["aaaaaaaa answers_request", "bbbbbbbb answers_request"]
    expected = {
        "aaaaaaaa answers_request": [0.8, 0.4901, 0.9433, 10],
        "bbbbbbbb answers_request": [0.3, 0.1078, 0.6032, 10],
    }
    for series, want in expected.items():
        assert got[series] == pytest.approx(want, abs=1e-3)


def test_alerts_panel_returns_the_alert_row(scratch_db):
    rows = as_reader(sql_of("Alerts"))
    assert [r[1:3] for r in rows] == [["warn", "orphan_span_rate"]]
