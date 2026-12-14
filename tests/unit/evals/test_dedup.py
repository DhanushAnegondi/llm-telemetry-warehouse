from evalitems import item

from evals.dedup import dedup

BASE = (
    "please write a short story about a lighthouse keeper who finds a message in a bottle "
    "on a stormy night and decides to sail across the bay to find the sender before the "
    "winter ice closes the harbour for the season"
)


def test_two_near_identical_texts_keep_the_first():
    # 40 words, last word changed: word 3-grams share 37 of 39, Jaccard 0.95 >= 0.8
    near = BASE.rsplit(" ", 1)[0] + " year"
    kept = dedup([item(1, BASE), item(2, near.upper())])
    assert [i.item_id for i in kept] == [item(1, BASE).item_id]


def test_two_different_texts_are_both_kept_in_distinct_clusters():
    other = "translate the following table of quarterly revenue figures into french please"
    kept = dedup([item(1, BASE), item(2, other)])
    assert len(kept) == 2
    assert kept[0].minhash_cluster != kept[1].minhash_cluster


def test_text_without_spaces_uses_character_shingles():
    a = "请帮我写一首关于秋天的诗歌描述落叶和夕阳的景色"
    kept = dedup([item(1, a), item(2, a + "。"), item(3, "今天天气怎么样")])
    assert [i.item_id for i in kept] == [item(1, a).item_id, item(3, "x").item_id]
