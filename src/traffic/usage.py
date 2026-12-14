from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache

import tiktoken

from traffic.wildchat import Message

TOKENS_PER_MESSAGE = 3
REPLY_PRIMING = 3


@dataclass(frozen=True, slots=True)
class Usage:
    input_tokens: int
    output_tokens: int


@lru_cache(maxsize=1)
def encoding() -> tiktoken.Encoding:
    return tiktoken.get_encoding("cl100k_base")


@lru_cache(maxsize=65536)
def tokens(text: str) -> int:
    return len(encoding().encode_ordinary(text))


def rebuild_usage(history: Sequence[Message], reply: str) -> Usage:
    prompt = sum(TOKENS_PER_MESSAGE + tokens(m.role) + tokens(m.content) for m in history)
    return Usage(input_tokens=prompt + REPLY_PRIMING, output_tokens=tokens(reply))
