import time
from collections.abc import Callable, Iterable, Sequence
from datetime import UTC, datetime, timedelta
from typing import Protocol

from opentelemetry.trace import SpanKind

import genai
from genai import Producer, SendStats

ID_SOURCE = "wildchat-1m"
PROVIDER = "openai"
PROMPT_VERSION = "wildchat-unknown"
USAGE_SOURCE = "rebuilt:tiktoken-cl100k_base:cookbook"
FLUSH_EVERY_TURNS = 1000  # 2,000 spans per flush, under the 8,192-span queue
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


class Message(Protocol):
    role: str
    content: str


class Usage(Protocol):
    input_tokens: int
    output_tokens: int


class Turn(Protocol):
    """Fields read from traffic.wildchat.Turn (M1.2); timestamp is the assistant message's."""

    turn_identifier: int
    conversation_hash: str
    model: str
    timestamp: datetime
    country: str | None
    language: str
    toxic: bool
    redacted: bool
    turn_index: int
    history: Sequence[Message]
    reply: str


Rebuild = Callable[[Sequence[Message], str], Usage]


def _event_ns(ts: datetime) -> int:
    return (ts - EPOCH) // timedelta(microseconds=1) * 1000


def _messages(role_texts: Iterable[tuple[str, str]]) -> list[dict]:
    return [{"role": r, "parts": [{"type": "text", "content": t}]} for r, t in role_texts]


def _send(producer: Producer, turn: Turn, at_ns: int, usage: Usage) -> None:
    app = {
        "app.feature": "wildchat-gpt4" if turn.model.startswith("gpt-4") else "wildchat-gpt35",
        "app.tenant": turn.country or "unknown",
        "app.prompt_version": PROMPT_VERSION,
        "gen_ai.conversation.id": turn.conversation_hash,
        "app.turn_index": turn.turn_index,
        "app.language": turn.language,
        "app.toxic": turn.toxic,
        "app.redacted": turn.redacted,
    }
    key = str(turn.turn_identifier)
    with genai.span(producer, "chat_turn", SpanKind.SERVER, at_ns, attributes=app, id_key=key):
        with genai.chat_span(producer, turn.model, PROVIDER, at_ns) as chat:
            chat.set_attributes(app)
            chat.set_attribute("gen_ai.response.model", turn.model)
            genai.record_usage(chat, usage.input_tokens, usage.output_tokens, source=USAGE_SOURCE)
            genai.record_content(
                chat,
                _messages((m.role, m.content) for m in turn.history),
                _messages([("assistant", turn.reply)]),
            )


def replay(turns: Iterable[Turn], speed: float, producer: Producer, rebuild: Rebuild) -> SendStats:
    """Sends turns in event-time order, paced at speed x real time, then the end-of-run marker."""
    sent = 0
    first_ns = last_ns = None
    started = time.monotonic()
    for turn in turns:
        last_ns = _event_ns(turn.timestamp)
        first_ns = last_ns if first_ns is None else first_ns
        wait_s = started + (last_ns - first_ns) / 1e9 / speed - time.monotonic()
        if wait_s > 0:
            time.sleep(wait_s)
        _send(producer, turn, last_ns, rebuild(turn.history, turn.reply))
        sent += 1
        if sent % FLUSH_EVERY_TURNS == 0:
            producer.provider.force_flush(genai.FLUSH_TIMEOUT_MS)
    if last_ns is None:
        raise ValueError("replay got no turns: expected at least one turn of the month")
    return genai.end_of_run(producer, last_ns, sent)
