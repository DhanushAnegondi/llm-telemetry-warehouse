from scripts.build_labels import binary_labels, stratified_sample


def row(i: int, helpfulness: int) -> dict:
    return {
        "prompt": f"p{i}",
        "response": f"r{i}",
        "helpfulness": helpfulness,
        "correctness": 3,
        "coherence": 3,
        "complexity": 1,
        "verbosity": 2,
    }


def test_labels_are_true_from_three_up():
    got = binary_labels({"helpfulness": 3, "correctness": 2, "coherence": 4, "verbosity": 1})
    assert got == {"answers_request": True, "correct": False, "coherent": True}


def test_allocation_follows_helpfulness_shares_by_largest_remainder():
    rows = [row(i, 4) for i in range(6)] + [row(i, 3) for i in range(6, 8)]
    rows += [row(i, 2) for i in range(8, 10)]
    picked = stratified_sample(rows, 5, "s1")
    counts = {h: sum(r["helpfulness"] == h for r in picked) for h in (4, 3, 2)}
    assert counts == {4: 3, 3: 1, 2: 1}


def test_same_seed_same_rows_other_seed_other_rows():
    rows = [row(i, i % 5) for i in range(100)]
    assert stratified_sample(rows, 20, "s1") == stratified_sample(rows, 20, "s1")
    assert stratified_sample(rows, 20, "s1") != stratified_sample(rows, 20, "s2")


def test_a_tied_remainder_goes_to_the_lower_helpfulness():
    rows = [row(i, 4) for i in range(5)] + [row(i, 3) for i in range(5, 8)]
    rows += [row(i, 2) for i in range(8, 10)]
    picked = stratified_sample(rows, 5, "s1")
    counts = {h: sum(r["helpfulness"] == h for r in picked) for h in (4, 3, 2)}
    assert counts == {4: 2, 3: 2, 2: 1}
