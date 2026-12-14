import pytest

from dqkit import Check, discover, main


def make_dir(tmp_path, names):
    for name in names:
        (tmp_path / name).write_text("")
    return tmp_path


def test_discover_takes_severity_and_kind_from_the_file_name(tmp_path):
    make_dir(tmp_path, ["a.error.sql", "b.warn.py", "_helper.py", "notes.md", "c.d.error.sql"])
    assert discover(tmp_path) == [
        Check("a", "error", "sql", tmp_path / "a.error.sql"),
        Check("b", "warn", "py", tmp_path / "b.warn.py"),
        Check("c.d", "error", "sql", tmp_path / "c.d.error.sql"),
    ]


@pytest.mark.parametrize(
    "names",
    [["c.sql"], ["c.fatal.sql"], ["a.error.sql", "a.warn.sql"], ["a.error.sql", "a.warn.py"]],
)
def test_discover_rejects_a_name_without_severity_and_a_duplicate_id(tmp_path, names):
    make_dir(tmp_path, names)
    with pytest.raises(ValueError):
        discover(tmp_path)


def test_main_exits_2_on_a_bad_check_name_and_on_a_missing_directory(tmp_path, monkeypatch):
    monkeypatch.setenv("PG_DSN", "postgresql://unused")
    monkeypatch.setenv("DQ_CHECKS_DIR", str(make_dir(tmp_path, ["nosuffix.sql"])))
    assert main([]) == 2
    monkeypatch.setenv("DQ_CHECKS_DIR", str(tmp_path / "absent"))
    assert main([]) == 2


def test_main_needs_a_checks_directory_and_a_dsn(tmp_path, monkeypatch):
    monkeypatch.delenv("DQ_CHECKS_DIR", raising=False)
    with pytest.raises(SystemExit) as no_dir:
        main([])
    assert no_dir.value.code == 2
    monkeypatch.setenv("DQ_CHECKS_DIR", str(make_dir(tmp_path, ["a.error.sql"])))
    monkeypatch.delenv("PG_DSN", raising=False)
    with pytest.raises(SystemExit) as no_dsn:
        main([])
    assert no_dsn.value.code == 2
