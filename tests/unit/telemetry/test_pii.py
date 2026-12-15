import json
import re
import unicodedata
from pathlib import Path

import pytest

from telemetry import pii

CONFIG = Path("collector/config.yaml")
SPACES = " \u00a0\u1680\u2000-\u200a\u202f\u205f\u3000"


def test_patterns_are_the_collector_blocked_values():
    pats = pii.patterns(CONFIG)
    assert [p.pattern for p in pats] == [
        r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}",
        r"(\+?\d{1,3}(?:[\t\n\f\r" + SPACES + r".-]|\\{1,2}[nrt])?)?\(?\d{3}\)?"
        r"(?:[\t\n\f\r" + SPACES + r".-]|\\{1,2}[nrt])?\d{3}"
        r"(?:[\t\n\f\r" + SPACES + r".-]|\\{1,2}[nrt])?\d{4}",
    ]


def test_scan_masks_and_counts_an_email_and_a_phone():
    text = "mail bob@example.com, call 555-123-4567"
    assert pii.scan(text, pii.patterns(CONFIG)) == ("mail ****, call ****", 2)


def test_scan_of_collector_masked_text_counts_nothing():
    assert pii.scan("mail ****", pii.patterns(CONFIG)) == ("mail ****", 0)


def test_patterns_skip_a_comment_line_between_items(tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text("    blocked_values:\n      - 'a+'\n      # phones\n      - b+\n  batch:\n")
    assert [p.pattern for p in pii.patterns(config)] == ["a+", "b+"]


def test_collector_patterns_mask_a_phone_split_by_json_escaped_whitespace():
    text = "call 555\n123\t4567 or 555\r123 4567, mail bob@example.com"
    raw = json.dumps([{"content": text}], ensure_ascii=False)
    for p in pii.patterns(CONFIG):
        raw = re.compile(p.pattern, re.ASCII).sub(pii.MASK, raw)
    assert json.loads(raw) == [{"content": "call **** or ****, mail ****"}]


CASES = [
    ("ascii", "call 555-123-4567", "call ****"),
    ("arabic_indic_digits", "call ٥٥٥-١٢٣-٤٥٦٧", "call ****"),
    ("nbsp_separator", "call 555\u00a0123\u00a04567", "call ****"),
    ("line_separator_is_not_a_space", "call 555\u2028123\u20284567", "call 555\u2028123\u20284567"),
    ("iso_timestamp", "at 2024-02-14T10:23:45.123456Z", "at 2024-02-14T10:23:45.123456Z"),
    ("hex_hash_digit_run", "hash 255d62e2ad8313107496975bd1124d5c", "hash 255d62e2ad****bd1124d5c"),
    ("dotted_version", "v123.456.7890", "v****"),
]


@pytest.mark.parametrize(("case", "text", "masked"), CASES, ids=[c[0] for c in CASES])
def test_lander_masks_digits_and_spaces_like_the_collector(case, text, masked):
    assert pii.scan(text, pii.patterns(CONFIG))[0] == masked


def test_the_space_class_is_unicode_zs_plus_ascii_tab_newline_form_feed_return():
    spaces = {chr(c) for c in range(0x110000) if unicodedata.category(chr(c)) == "Zs"}
    spaces |= set("\t\n\f\r")
    phone = pii.patterns(CONFIG)[1]
    other = (chr(c) for c in range(0x110000) if unicodedata.category(chr(c)) != "Nd")
    hits = {c for c in other if phone.fullmatch(f"555{c}123{c}4567")}
    assert hits == spaces | set(".-")


def test_a_space_class_outside_brackets_is_refused(tmp_path):
    config = tmp_path / "c.yaml"
    config.write_text("blocked_values:\n  - 'a\\p{Zs}b'\n")
    with pytest.raises(ValueError, match="inside"):
        pii.patterns(config)
