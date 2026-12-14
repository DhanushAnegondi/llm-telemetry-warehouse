import hashlib
import json
import re

import pytest
from evalitems import item

from evals.freeze import freeze

PATS = [re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")]
META = {
    "sampler": {"seed": "t:1"},
    "source_window": ["2024-02-01T00:00:00Z", "2024-03-01T00:00:00Z"],
}


def sha(path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_freeze_twice_gives_the_same_version_and_sha(tmp_path):
    items = [item(1, "hello there"), item(2, "how do magnets work")]
    a = freeze(items, "t", tmp_path, META, PATS)
    b = freeze(list(reversed(items)), "t", tmp_path, META, PATS)
    assert (a.version, a.sha256) == (1, b.sha256) and b.version == 1
    assert sha(tmp_path / "datasets/t/v1/items.parquet") == a.sha256


def test_a_changed_item_makes_a_new_version_and_leaves_the_old_one(tmp_path):
    a = freeze([item(1, "hello there"), item(2, "how do magnets work")], "t", tmp_path, META, PATS)
    b = freeze([item(1, "hello there"), item(2, "how do magnets fail")], "t", tmp_path, META, PATS)
    assert b.version == 2 and b.sha256 != a.sha256
    assert sha(tmp_path / "datasets/t/v1/items.parquet") == a.sha256
    manifest = json.loads((tmp_path / "datasets/t/v2/manifest.json").read_text())
    assert (manifest["version"], manifest["sha256"], manifest["parent_version"]) == (2, b.sha256, 1)


def test_an_item_with_a_pii_hit_is_refused(tmp_path):
    with pytest.raises(ValueError, match="leak"):
        freeze([item(1, "mail me at jo@example.com")], "t", tmp_path, META, PATS)
    assert not (tmp_path / "datasets/t/v1").exists()


def test_the_path_is_relative_to_the_evals_root_and_names_the_items_file(tmp_path):
    dv = freeze([item(1, "hello there")], "t", tmp_path, META, PATS)
    assert dv.path == "datasets/t/v1/items.parquet"
    assert sha(tmp_path / dv.path) == dv.sha256


def test_a_registered_version_number_is_never_reused(tmp_path):
    # v1..v3 registered (v3 deleted, its directory gone): the next number is 4, not 1
    a = freeze([item(1, "hello there")], "t", tmp_path, META, PATS, floor=3)
    assert (a.version, a.path) == (4, "datasets/t/v4/items.parquet")
    assert freeze([item(1, "hello there")], "t", tmp_path, META, PATS, floor=4) == a
    # same file as v4, but v5 was registered since: a new number, never v4 again
    assert freeze([item(1, "hello there")], "t", tmp_path, META, PATS, floor=5).version == 6
