"""Live assistant: Claude Haiku 5.5, cached system prompt, one tool on a thread pool.

Order inside one model call (docs/design.md section 3 and 9): the raw API usage goes to the
usage log first, then the span gets its usage. The log is the provider side of reconciliation.
"""

import json
import re
import uuid
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import anthropic
from opentelemetry.trace import SpanKind

import genai
from telemetry.cost import Price, Usage, call_cost, pick_price

MODEL = "claude-haiku-5-5"
MAX_TOKENS = 1024
MAX_CALLS = 4  # model calls per answer (llm-engineering rule 8 allows 6)
AGENT = "ltw-assistant"

# USD per MTok, the two Haiku 5.5 tiers by prompt length (docs/sources/claude-api.md cl-4,
# docs/interfaces.md price table). 5-minute cache only (A-8). The math is telemetry.cost.
PROVIDER = "anthropic"
CHEAP_TIER_MAX_TOKENS = 100_000
PRICES = (
    Price(1, PROVIDER, MODEL, 0, 0, None, Decimal("0.10"), Decimal("0.50"),
          Decimal("0.01"), Decimal("0.125")),
    Price(2, PROVIDER, MODEL, CHEAP_TIER_MAX_TOKENS + 1, 0, None, Decimal("0.50"),
          Decimal("2.50"), Decimal("0.05"), Decimal("0.625")),
)  # fmt: skip

TOOL = {
    "name": "check_refund",
    "description": "Check refund eligibility under the return policy. Returns eligible, "
    "refund_percent and the reason. Call it for every refund or return question.",
    "input_schema": {
        "type": "object",
        "properties": {
            "days_since_delivery": {"type": "integer", "minimum": 0},
            "item_state": {"type": "string", "enum": ["unopened", "opened", "defective"]},
        },
        "required": ["days_since_delivery", "item_state"],
        "additionalProperties": False,
    },
}
# state -> (window in days, refund percent): the return policy in the system prompt
REFUND_RULES = {"unopened": (30, 100), "opened": (14, 50), "defective": (90, 100)}


class Stopped(Exception):
    """The model did not finish an answer (truncated, refused or out of steps)."""


class BudgetExceeded(Exception): ...


@dataclass(frozen=True)
class AgentResult:
    text: str
    calls: int
    cost_usd: Decimal


class Budget:
    def __init__(self, limit_usd: float | str):
        self.limit = Decimal(str(limit_usd))
        self.spent = Decimal(0)

    def check(self, reserve: Decimal) -> None:
        if self.spent + reserve > self.limit:
            raise BudgetExceeded(f"spent {self.spent} + reserve {reserve} > limit {self.limit}")

    def add(self, usage: dict) -> None:
        self.spent += cost_usd(usage)


def cost_usd(usage: dict) -> Decimal:
    """Price one logged usage block. input_tokens excludes cache tokens (cl-1)."""
    read = usage.get("cache_read_input_tokens") or 0
    write = usage.get("cache_creation_input_tokens") or 0
    total_in = (usage.get("input_tokens") or 0) + read + write
    priced = Usage(total_in, usage.get("output_tokens") or 0, read, write)
    return call_cost(priced, pick_price(PRICES, PROVIDER, MODEL, 0, total_in))


def reserve_usd(request_bytes: int, max_tokens: int, price: Price = PRICES[0]) -> Decimal:
    """Upper bound of the next call's cost, in the cheap price tier.

    A token covers at least one byte of the request, so tokens <= bytes; pricing every byte
    as an uncached write (the dearest input rate) and every output token at max_tokens
    cannot undershoot. A request whose bound passes the tier limit is refused, not repriced.
    """
    if request_bytes > CHEAP_TIER_MAX_TOKENS:
        raise Stopped(f"request of {request_bytes} bytes may pass {CHEAP_TIER_MAX_TOKENS} tokens")
    worst = Usage(request_bytes, max_tokens, cache_write=request_bytes)
    return call_cost(worst, price)


def check_refund(days_since_delivery: int, item_state: str) -> dict:
    d = days_since_delivery
    if not isinstance(d, int) or isinstance(d, bool) or not 0 <= d <= 3650:
        raise ValueError("days_since_delivery must be a whole number from 0 to 3650")
    if item_state not in REFUND_RULES:
        raise ValueError(f"item_state must be one of {sorted(REFUND_RULES)}")
    window, percent = REFUND_RULES[item_state]
    if d > window:
        why = f"{item_state} items can be returned within {window} days"
        return {"eligible": False, "refund_percent": 0, "reason": why}
    why = f"{item_state} item, {d} days after delivery, inside the {window} day window"
    return {"eligible": True, "refund_percent": percent, "reason": why}


def load_system(version: str) -> str:
    if not re.fullmatch(r"[a-z0-9-]+", version):
        raise ValueError("prompt version must match [a-z0-9-]+")
    return (Path(__file__).parent / "prompts" / f"{version}.md").read_text(encoding="utf-8")


def _part(block) -> dict | None:
    d = block if isinstance(block, dict) else block.model_dump(mode="json")
    if d["type"] == "text":
        return {"type": "text", "content": d["text"]}
    if d["type"] == "tool_use":
        return {"type": "tool_call", "id": d["id"], "name": d["name"], "arguments": d["input"]}
    if d["type"] == "tool_result":
        return {"type": "tool_call_response", "id": d["tool_use_id"], "response": d["content"]}
    return None  # thinking blocks carry no content we record


def _message(role: str, content) -> dict:
    blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content
    parts = [p for p in map(_part, blocks) if p]
    if parts and all(p["type"] == "tool_call_response" for p in parts):
        role = "tool"
    return {"role": role, "parts": parts}


def _run_tool(producer: genai.Producer, block) -> dict:
    """Runs on a pool worker; the span parent comes from the copied context."""
    with genai.span(producer, f"execute_tool {block.name}", SpanKind.INTERNAL) as span:
        span.set_attribute("gen_ai.operation.name", "execute_tool")
        span.set_attribute("gen_ai.tool.name", block.name)
        span.set_attribute("gen_ai.tool.call.id", block.id)
        span.set_attribute("gen_ai.tool.type", "function")
        args, replaced = genai.content_json(block.input)
        span.set_attribute("gen_ai.tool.call.arguments", args)
        try:
            if block.name != TOOL["name"]:
                raise ValueError(f"unknown tool {block.name}")
            result, err = check_refund(**block.input), False
        except (TypeError, ValueError) as e:
            result, err = {"error": str(e)}, True
        out, n = genai.content_json(result)
        span.set_attribute("gen_ai.tool.call.result", out)
        if replaced + n:
            span.set_attribute("app.content.surrogates_replaced", replaced + n)
    return {"type": "tool_result", "tool_use_id": block.id, "content": out, "is_error": err}


def _call(
    producer: genai.Producer,
    client: anthropic.Anthropic,
    req: dict,
    log: Path,
    budget: Budget | None,
    attrs: dict,
) -> tuple:
    if budget:
        body = json.dumps(req, default=lambda b: b.model_dump(mode="json"), ensure_ascii=False)
        budget.check(reserve_usd(len(body.encode()), MAX_TOKENS))
    started = datetime.now(UTC).isoformat()
    with genai.chat_span(producer, MODEL, "anthropic") as span:
        for k, v in attrs.items():
            span.set_attribute(k, v)
        resp = client.messages.create(**req)
        ended = datetime.now(UTC).isoformat()
        ctx = span.get_span_context()
        usage = resp.usage.model_dump(mode="json")
        line = {
            "response_id": resp.id,
            "model": resp.model,
            "trace_id": f"{ctx.trace_id:032x}",
            "span_id": f"{ctx.span_id:016x}",
            "started_at": started,
            "ended_at": ended,
            "usage": usage,
        }
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="utf-8") as f:
            f.write(json.dumps(line) + "\n")
        # the span gets everything the response carries before any step that can raise
        genai.record_usage(
            span,
            uncached_input_tokens=resp.usage.input_tokens,
            output_tokens=resp.usage.output_tokens,
            cache_read=resp.usage.cache_read_input_tokens or 0,
            cache_write=resp.usage.cache_creation_input_tokens or 0,
        )
        span.set_attribute("gen_ai.response.model", resp.model)
        span.set_attribute("gen_ai.response.id", resp.id)
        span.set_attribute("gen_ai.response.finish_reasons", [resp.stop_reason])
        genai.record_content(
            span,
            [_message(m["role"], m["content"]) for m in req["messages"]],
            [_message("assistant", resp.content)],
            [{"type": "text", "content": req["system"][0]["text"]}],
        )
        if budget:
            budget.add(usage)
    return resp, cost_usd(usage)


def answer(
    prompt: str,
    prompt_version: str,
    client: anthropic.Anthropic,
    log: Path,
    budget: Budget | None = None,
    *,
    producer: genai.Producer,
    propagate: bool = True,
    history: Sequence[dict] = (),
) -> AgentResult:
    """history: earlier turns as {"role", "content"} messages, sent before the prompt."""
    system = [
        {
            "type": "text",
            "text": load_system(prompt_version),
            "cache_control": {"type": "ephemeral"},  # 5-minute TTL (A-8)
        }
    ]
    messages = [*history, {"role": "user", "content": prompt}]
    conv = str(uuid.uuid4())
    attrs = {
        "gen_ai.conversation.id": conv,
        "app.feature": "assistant",
        "app.tenant": "internal",
        "app.prompt_version": prompt_version,
        "app.turn_index": 1,
        "app.language": "English",
        "app.toxic": False,
        "app.redacted": False,
    }
    root_attrs = attrs | {"gen_ai.operation.name": "invoke_agent", "gen_ai.agent.name": AGENT}
    total = Decimal(0)
    with (
        genai.span(producer, f"invoke_agent {AGENT}", SpanKind.INTERNAL, attributes=root_attrs),
        ThreadPoolExecutor(max_workers=4, thread_name_prefix="assistant-tool") as pool,
    ):
        for n in range(1, MAX_CALLS + 1):
            req = {
                "model": MODEL,
                "max_tokens": MAX_TOKENS,
                "output_config": {"effort": "low"},
                "system": system,
                "tools": [TOOL],
                "messages": messages,
            }
            resp, cost = _call(producer, client, req, log, budget, attrs)
            total += cost
            if resp.stop_reason == "end_turn":
                text = "".join(b.text for b in resp.content if b.type == "text")
                return AgentResult(text, n, total)
            if resp.stop_reason != "tool_use":
                raise Stopped(f"stop_reason {resp.stop_reason}")
            if n == MAX_CALLS:
                raise Stopped(f"still asking for tools after {MAX_CALLS} calls")
            uses = [b for b in resp.content if b.type == "tool_use"]
            futures = [
                genai.submit_in_context(pool, _run_tool, producer, b, propagate=propagate)
                for b in uses
            ]
            messages.append({"role": "assistant", "content": resp.content})
            messages.append({"role": "user", "content": [f.result() for f in futures]})
