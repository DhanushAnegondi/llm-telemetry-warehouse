from scripts import fetch_data


def test_the_targets_are_14_wildchat_shards_and_2_helpsteer2_files(tmp_path):
    targets = fetch_data.targets(tmp_path)
    assert len(targets) == 16
    assert targets[0] == (
        f"{fetch_data.WILDCHAT}/data/train-00000-of-00014.parquet",
        tmp_path / "wildchat" / "train-00000-of-00014.parquet",
    )
    assert targets[-1][1] == tmp_path / "helpsteer2" / "validation.jsonl.gz"


def test_a_file_with_the_remote_size_is_kept_and_a_short_one_is_downloaded(tmp_path, monkeypatch):
    done, got = tmp_path / "done.bin", tmp_path / "short.bin"
    done.write_bytes(b"abc")
    got.write_bytes(b"a")
    fetched = []
    monkeypatch.setattr(fetch_data, "remote_size", lambda url: 3)
    monkeypatch.setattr(fetch_data, "download", lambda url, path: fetched.append(path))
    fetch_data.fetch([("u1", done), ("u2", got)])
    assert fetched == [got]
