import json
import os
import re
import subprocess
import time
import urllib.error
from pathlib import Path

import pytest
from scripts.drills.scratch_stream import IMAGE, collector_up
from tests.unit.telemetry.spans import H05, TRACE_A, request, span
from tests.unit.telemetry.test_pii import CASES

import genai
from telemetry import pii

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]
PATS = pii.patterns(ROOT / "collector/config.yaml")
CONVERSATION = "255d62e2ad8313107496975bd1124d5c"
PROMPT_VERSION = "assistant-2026121501"


def messages(text):
    return genai.content_json([{"role": "user", "parts": [{"type": "text", "content": text}]}])[0]


def text_of(attr):
    return json.loads(attr)[0]["parts"][0]["content"]


def scratch_config(out):
    cfg = (ROOT / "collector/config.yaml").read_text()
    for old, new in [
        ("exporters:\n  rabbitmq:", "exporters:\n  file:\n    path: /out/traces.json\n  rabbitmq:"),
        ("exporters: [rabbitmq]", "exporters: [file]"),
    ]:
        assert cfg.count(old) == 1
        cfg = cfg.replace(old, new)
    path = out / "config.yaml"
    path.write_text(cfg)
    path.chmod(0o644)
    return path, re.search(r"http:\n\s+endpoint: 0\.0\.0\.0:(\d+)", cfg)[1]


def docker(*args):
    return subprocess.run(["docker", *args], check=True, capture_output=True, text=True).stdout


@pytest.fixture(scope="module")
def collected(tmp_path_factory):
    out = tmp_path_factory.mktemp("collector")
    out.chmod(0o777)
    name = f"ltw-scratch-{os.getpid()}"
    ids = {"gen_ai.conversation.id": CONVERSATION, "app.prompt_version": PROMPT_VERSION}
    ids["gen_ai.input.messages"] = messages("mail bob@example.com")
    spans = [span(TRACE_A, bytes([1] * 8), "ids", H05, H05, ids)]
    spans += [
        span(TRACE_A, bytes([i + 2] * 8), case, H05, H05, {"gen_ai.input.messages": messages(t)})
        for i, (case, t, _) in enumerate(CASES)
    ]
    body = request(("assistant", spans))
    docker("network", "create", name)
    try:
        run = ["run", "-d", "--name", name, "--network", name, "--memory", "512m", "-e"]
        config, http_port = scratch_config(out)
        run += ["RABBITMQ_DEFAULT_USER=x", "-e", "RABBITMQ_DEFAULT_PASS=y"]
        run += [
            "-p",
            f"127.0.0.1::{http_port}",
            "-v",
            f"{config}:/etc/otelcol-contrib/config.yaml:ro",
        ]
        docker(*run, "-v", f"{out}:/out", IMAGE)
        port = docker("port", name, f"{http_port}/tcp").split(":")[-1].strip()
        for _ in range(60):
            try:
                assert collector_up(f"http://127.0.0.1:{port}", body) == 200
                break
            except (urllib.error.URLError, ConnectionError):
                time.sleep(0.5)
        else:
            raise RuntimeError(f"{name} did not accept the request in 30 s")
        docker("stop", name)
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)
        subprocess.run(["docker", "network", "rm", name], capture_output=True)
    got = {}
    for line in (out / "traces.json").read_text().split("\n")[:-1]:
        for rs in json.loads(line)["resourceSpans"]:
            for ss in rs["scopeSpans"]:
                for s in ss["spans"]:
                    attrs = {a["key"]: a["value"].get("stringValue") for a in s["attributes"]}
                    got.setdefault(s["name"], attrs)
    return got


def test_collector_masks_content_and_keeps_the_conversation_id_and_prompt_version(collected):
    ids = collected["ids"]
    assert text_of(ids["gen_ai.input.messages"]) == "mail ****"
    assert ids["gen_ai.conversation.id"] == CONVERSATION
    assert ids["app.prompt_version"] == PROMPT_VERSION


@pytest.mark.parametrize(("case", "text", "masked"), CASES, ids=[c[0] for c in CASES])
def test_collector_and_lander_mask_the_same_text(collected, case, text, masked):
    attr = messages(text)
    assert text_of(collected[case]["gen_ai.input.messages"]) == masked
    assert text_of(pii.scan(attr, PATS)[0]) == masked
