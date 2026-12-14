from traffic.__main__ import main


def test_a_root_without_shards_exits_2_and_names_the_folder(tmp_path, capsys):
    (tmp_path / "wildchat").mkdir()
    argv = ["--month", "2024-02", "--root", str(tmp_path), "--run", "r-test"]
    assert main(argv) == 2
    assert "wildchat" in capsys.readouterr().err


def test_a_root_that_is_the_shard_folder_itself_exits_2(tmp_path, capsys):
    (tmp_path / "train-00000.parquet").write_bytes(b"")
    argv = ["--month", "2024-02", "--root", str(tmp_path), "--run", "r-test"]
    assert main(argv) == 2
