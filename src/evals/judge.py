"""Claude Sonnet 5.5 judge: binary rubric items, structured output, fingerprint, cost guard.

No server-side fallbacks on purpose: a fallback model would answer under this judge's name.
Every response `model` is compared with the registered one, so a swap stops the run.
"""

import hashlib
import json
import threading
import time
from dataclasses import dataclass, replace
from decimal import Decimal
from pathlib import Path

from assistant import agent
from telemetry.cost import Price

MODEL = "claude-sonnet-5-5"
OPUS = "claude-opus-5-5"
RUBRIC_VERSION = "r2"  # r1 kept for the record: kappa 0.28 / 0.16 / 0.31
PARAMS = {"max_tokens": 2048, "effort": "low"}
ITEMS = ("answers_request", "correct", "coherent")
PROMPTS = Path(__file__).parent / "prompts"

# USD per MTok (docs/sources/claude-api.md cl-4; 5-minute cache writes)
PRICES = {
    MODEL: {"input": Decimal(2), "write": Decimal("2.50"), "read": Decimal("0.10"), "output": 10},
    OPUS: {"input": Decimal(4), "write": Decimal(5), "read": Decimal("0.20"), "output": 20},
}
MTOK = Decimal(1_000_000)
PRICE_KEYS = ("input", "output", "read", "write")  # telemetry.cost.Price order

VERDICT_SCHEMA = {
    "type": "object",
    "properties": {"rationale": {"type": "string"}} | {k: {"type": "boolean"} for k in ITEMS},
    "required": ["rationale", *ITEMS],
    "additionalProperties": False,
}
PAIR_SCHEMA = {
    "type": "object",
    "properties": {
        "rationale": {"type": "string"},
        "better": {"type": "string", "enum": ["A", "B"]},
    },
    "required": ["rationale", "better"],
    "additionalProperties": False,
}


class FingerprintMismatch(Exception):
    """The API answered with another model than the registered judge (exit 3)."""


class BudgetExceeded(Exception):
    """The next call could take the run over its dollar cap (exit 5)."""


class Budget:
    """Dollar cap per run; reserves the worst case of each call before it is sent."""

    def __init__(self, limit_usd) -> None:
        self.limit = Decimal(str(limit_usd))
        self.spent = Decimal(0)
        self.reserved = Decimal(0)
        self.lock = threading.Lock()

    def reserve(self, usd: Decimal) -> None:
        with self.lock:
            if self.spent + self.reserved + usd > self.limit:
                raise BudgetExceeded(f"spent {self.spent:.4f} + next {usd:.4f} > {self.limit}")
            self.reserved += usd

    def settle(self, reserved: Decimal, cost: Decimal) -> None:
        with self.lock:
            self.reserved -= reserved
            self.spent += cost


@dataclass(frozen=True)
class JudgeVersion:
    model: str  # must equal the `model` of every API response
    prompt_sha256: str
    rubric_version: str
    params: dict

    @property
    def fingerprint(self) -> str:
        key = [self.model, self.prompt_sha256, self.rubric_version, self.params]
        return hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()


@dataclass(frozen=True)
class Judgment:
    verdict: dict
    rationale: str
    cost_usd: Decimal
    usage: dict
    latency_s: float
    response_id: str


def load_prompt(name: str) -> tuple[str, str]:
    text = (PROMPTS / f"{name}.md").read_text(encoding="utf-8")
    return text, hashlib.sha256(text.encode()).hexdigest()


def judge_version(rubric: str = RUBRIC_VERSION, model: str = MODEL) -> tuple[JudgeVersion, str]:
    system, sha = load_prompt(f"judge-{rubric}")
    return JudgeVersion(model, sha, rubric, PARAMS), system


def cost_usd(usage, model: str = MODEL) -> Decimal:
    """input_tokens excludes cache tokens (cl-1)."""
    price = PRICES[model]
    total = (
        (usage.input_tokens or 0) * price["input"]
        + (usage.cache_creation_input_tokens or 0) * price["write"]
        + (usage.cache_read_input_tokens or 0) * price["read"]
        + (usage.output_tokens or 0) * price["output"]
    )
    return total / MTOK


def envelope(tag: str, text: str) -> str:
    """Untrusted text: `<` escaped so it cannot close or open a tag (llm-engineering rule 20)."""
    return f"<{tag}>\n{text.replace('<', '&lt;')}\n</{tag}>"


def ask(content: str, schema: dict, jv: JudgeVersion, client, budget: Budget, system: str):
    req = {
        "model": jv.model,
        "max_tokens": jv.params["max_tokens"],
        "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        "output_config": {
            "effort": jv.params["effort"],
            "format": {"type": "json_schema", "schema": schema},
        },
        "messages": [{"role": "user", "content": content}],
    }
    p = PRICES[jv.model]
    price = Price(0, "anthropic", jv.model, 0, 0, None, *(p[k] for k in PRICE_KEYS))
    body = json.dumps(req, ensure_ascii=False)
    reserve = agent.reserve_usd(len(body.encode()), jv.params["max_tokens"], price)
    budget.reserve(reserve)
    started = time.monotonic()
    try:
        resp = client.messages.create(**req)
    except BaseException:
        budget.settle(reserve, Decimal(0))
        raise
    cost = cost_usd(resp.usage, jv.model)
    budget.settle(reserve, cost)
    if resp.model != jv.model:
        raise FingerprintMismatch(f"judge answered as {resp.model}, registered {jv.model}")
    if resp.stop_reason != "end_turn":
        raise ValueError(f"judge stopped with {resp.stop_reason}")
    text = "".join(b.text for b in resp.content if b.type == "text")
    data = json.loads(text)
    props = schema["properties"]
    if not isinstance(data, dict) or set(data) != set(props):
        raise ValueError(f"judge output keys {sorted(data)} != {sorted(props)}")
    for k, spec in props.items():
        kind = {"boolean": bool, "string": str}[spec["type"]]
        if not isinstance(data[k], kind) or data[k] not in spec.get("enum", [data[k]]):
            raise ValueError(f"judge output {k}={data[k]!r} breaks the schema")
    usage = {
        "input_tokens": resp.usage.input_tokens,
        "output_tokens": resp.usage.output_tokens,
        "cache_read_input_tokens": resp.usage.cache_read_input_tokens or 0,
        "cache_creation_input_tokens": resp.usage.cache_creation_input_tokens or 0,
    }
    return data, Judgment({}, data["rationale"], cost, usage, time.monotonic() - started, resp.id)


def judge(
    prompt: str,
    response: str,
    jv: JudgeVersion,
    client,
    budget: Budget,
    system: str,
    history=(),
):
    """history: the earlier turns of a multi-turn item, shown before the prompt."""
    content = envelope("prompt", prompt) + "\n" + envelope("response", response)
    if history:
        convo = "\n".join(f"{t['role']}: {t['content']}" for t in history)
        content = envelope("conversation", convo) + "\n" + content
    data, meta = ask(content, VERDICT_SCHEMA, jv, client, budget, system)
    return replace(meta, verdict={k: data[k] for k in ITEMS})


def prefer(prompt: str, a: str, b: str, jv: JudgeVersion, client, budget: Budget, system: str):
    """Pairwise: which response is more helpful, "A" or "B"."""
    content = "\n".join(
        [envelope("prompt", prompt), envelope("response_A", a), envelope("response_B", b)]
    )
    data, meta = ask(content, PAIR_SCHEMA, jv, client, budget, system)
    return data["better"], meta
