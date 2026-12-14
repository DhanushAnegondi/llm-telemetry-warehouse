import json
import re
from pathlib import Path

from telemetry import pii

CONFIG = Path("collector/config.yaml")


def test_patterns_are_the_collector_blocked_values():
    pats = pii.patterns(CONFIG)
    assert [p.pattern for p in pats] == [
        r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}",
        r"(\+?\d{1,3}(?:[\s.-]|\\{1,2}[nrt])?)?\(?\d{3}\)?"
        r"(?:[\s.-]|\\{1,2}[nrt])?\d{3}(?:[\s.-]|\\{1,2}[nrt])?\d{4}",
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
