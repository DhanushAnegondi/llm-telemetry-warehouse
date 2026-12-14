import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DEV_NAME = r"(?:lander\.STREAM|[\"']otlp_spans[\"'])"
ALIAS = re.compile(rf"^\s*(\w+)\s*=\s*{DEV_NAME}\s*$", re.M)
SPIKE_TO_DEV = re.compile(r"^STREAM\s*=\s*[\"']otlp_spans[\"']|read_stream\(\s*[\"']otlp", re.M)


def violations(text, collector_port=True):
    arg = "|".join([DEV_NAME, r"\bSTREAM\b", *(rf"\b{n}\b" for n in ALIAS.findall(text))])
    found = []
    if re.search(rf"publish_batch\(\s*(?:{arg})", text):
        found.append("publish_batch to the dev stream")
    if re.search(rf"basic_publish\([^)]*?(?:{arg})", text, re.S):
        found.append("basic_publish to the dev stream")
    if collector_port and re.search(r"\b4318\b", text):
        found.append("dev collector port 4318")
    return found


def sources(*globs):
    here = Path(__file__).resolve()
    return [p for g in globs for p in sorted(ROOT.glob(g)) if p.resolve() != here]


BYPASSES = {
    "publish_batch across a line break": "s.publish_batch(\n    lander.STREAM,\n    [(a, {})],\n)",
    "variable holding lander.STREAM": "name = lander.STREAM\ns.publish_batch(name, [])",
    "variable holding the literal": 'name = "otlp_spans"\ns.publish_batch(\n  name, [])',
    "basic_publish positional": 'ch.basic_publish("", "otlp_spans", body)',
    "basic_publish keyword": 'ch.basic_publish(exchange="", routing_key=lander.STREAM, body=b)',
    "basic_publish across lines": 'ch.basic_publish(\n    "",\n    "otlp_spans",\n    body,\n)',
    "dev collector port": 'URL = "http://127.0.0.1:4318/v1/traces"',
}
CLEAN = {
    "own stream": 'name = stream_name("test")\ns.publish_batch(name, [])',
    "patch only": 'monkeypatch.setattr(lander, "STREAM", name)',
    "lock on the dev name": "ledger.lock(dsn, lander.CONSUMER, lander.STREAM)",
    "basic_publish own": 'ch.basic_publish("", name, body)',
}


@pytest.mark.parametrize("text", BYPASSES.values(), ids=BYPASSES.keys())
def test_the_guard_catches_each_bypass(text):
    assert violations(text)


@pytest.mark.parametrize("text", CLEAN.values(), ids=CLEAN.keys())
def test_the_guard_passes_a_publish_to_an_own_stream(text):
    assert violations(text) == []


def test_no_test_or_script_publishes_to_the_dev_stream_otlp_spans():
    hits = {
        str(p.relative_to(ROOT)): v
        for p in sources("tests/**/*.py", "scripts/**/*.py")
        if (v := violations(p.read_text(), collector_port="drills" not in p.parts))
    }
    assert hits == {}


def test_spikes_do_not_read_the_dev_stream():
    hits = [
        str(p.relative_to(ROOT))
        for p in sources("scripts/spikes/*.py")
        if SPIKE_TO_DEV.search(p.read_text())
    ]
    assert hits == []
