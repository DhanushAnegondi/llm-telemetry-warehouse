import json
from collections import Counter
from pathlib import Path

import pytest

from evals.calibrate import draw_labels

LABELS = Path("data/labels")


def rows(n: int) -> list[dict]:
    attrs = {"correctness": 3, "coherence": 4, "complexity": 1, "verbosity": 2}
    return [
        {"prompt": f"p{i // 2}", "response": f"r{i}", "helpfulness": i % 5, **attrs}
        for i in range(n)
    ]


def test_a_new_label_set_is_disjoint_from_the_old_one_seeded_and_stratified():
    rs = rows(100)  # 20 rows per helpfulness level 0-4
    old = draw_labels(rs, set(), 30, "s1")
    used = {r["item_id"] for r in old}
    new = draw_labels(rs, used, 30, "s2")
    assert len(new) == 30 and not used & {r["item_id"] for r in new}
    assert new == draw_labels(rs, used, 30, "s2")
    # 70 rows left, 14 per level: 30 * 14 / 70 = 6 per level
    assert Counter(r["helpfulness"] for r in new) == dict.fromkeys(range(5), 6)
    assert all(r["answers_request"] == (r["helpfulness"] >= 3) for r in new)


@pytest.mark.skipif(not (LABELS / "hs2-val-300-s2.jsonl").exists(), reason="make labels first")
def test_the_real_s1_and_s2_label_sets_do_not_overlap():
    ids = [
        {json.loads(line)["item_id"] for line in (LABELS / f"hs2-val-300-{s}.jsonl").open()}
        for s in ("s1", "s2")
    ]
    assert len(ids[0]) == len(ids[1]) == 300
    assert not ids[0] & ids[1]
