import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEV = r"(lander\.STREAM|[\"']otlp_spans[\"']|\bSTREAM\b)"
PUBLISH_TO_DEV = re.compile(r"publish_batch\(\s*" + DEV)
SPIKE_TO_DEV = re.compile(r"^STREAM\s*=\s*[\"']otlp_spans[\"']|\b4318\b|read_stream\(\s*[\"']otlp")


def sources(*globs):
    here = Path(__file__).resolve()
    return [p for g in globs for p in sorted(ROOT.glob(g)) if p.resolve() != here]


def test_no_test_or_script_publishes_to_the_dev_stream_otlp_spans():
    hits = [
        f"{p.relative_to(ROOT)}:{n}"
        for p in sources("tests/**/*.py", "scripts/**/*.py")
        for n, line in enumerate(p.read_text().splitlines(), 1)
        if PUBLISH_TO_DEV.search(line)
    ]
    assert hits == []


def test_spikes_do_not_post_to_the_dev_collector_or_read_the_dev_stream():
    hits = [
        f"{p.relative_to(ROOT)}:{n}"
        for p in sources("scripts/spikes/*.py")
        for n, line in enumerate(p.read_text().splitlines(), 1)
        if SPIKE_TO_DEV.search(line)
    ]
    assert hits == []


def test_the_guard_patterns_catch_the_two_known_offenders():
    assert PUBLISH_TO_DEV.search("stream.publish_batch(lander.STREAM, [(MSG_A, {})])")
    assert PUBLISH_TO_DEV.search('s.publish_batch("otlp_spans", [])')
    assert not PUBLISH_TO_DEV.search("stream.publish_batch(name, [(MSG_A, {})])")
    assert SPIKE_TO_DEV.search('STREAM = "otlp_spans"')
    assert not SPIKE_TO_DEV.search("STREAM = f'otlp_spans_spike_{pid}'")
