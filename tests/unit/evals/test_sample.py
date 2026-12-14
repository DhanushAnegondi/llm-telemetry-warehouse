import json
import re

from evalitems import item

from evals.sample import allocate, redact, stratum


def row(**kw):
    base = {
        "feature": "wildchat-gpt35",
        "model": "gpt-3.5-turbo-0125",
        "turn_index": 2,
        "max_call_output_tokens": 46,
        "redacted": False,
        "n_errors": 0,
    }
    return base | kw


def test_stratum_has_the_six_fields_of_interfaces_13():
    assert stratum(row()) == "wildchat-gpt35|gpt-3.5-turbo-0125|turn2-3|short|plain|ok"
    s = stratum(row(turn_index=8, max_call_output_tokens=1018, redacted=True, n_errors=1))
    assert s == "wildchat-gpt35|gpt-3.5-turbo-0125|turn8+|long|redacted|error"
    assert stratum(row(turn_index=1)).split("|")[2] == "turn1"
    assert stratum(row(turn_index=7)).split("|")[2] == "turn4-7"


def test_allocation_is_proportional_with_a_floor():
    # 100 of 1000: a 90, b 9.5, c 0.5; the spare seat goes to b (tie on remainder, key order);
    # c is raised to its floor, capped by its size 5
    assert allocate({"a": 900, "b": 95, "c": 5}, 100, floor=10) == {"a": 90, "b": 10, "c": 5}
    assert allocate({"a": 900, "b": 95, "c": 5}, 100, floor=0) == {"a": 90, "b": 10, "c": 0}


def test_redact_masks_both_texts_and_counts_hits():
    pats = [re.compile(r"\d{3}-\d{4}")]
    (out,), hits = redact([item(1, "call 555-1234", out="or 555-9876")], pats)
    assert hits == 2
    assert "555" not in out.messages_json + out.reference_output_json
    assert json.loads(out.messages_json)[0]["parts"][0]["content"] == "call ****"


def test_an_empty_window_allocates_nothing():
    assert allocate({}, 300) == {}
