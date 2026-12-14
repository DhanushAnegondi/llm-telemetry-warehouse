"""Integration smoke: 10 real WildChat turns through genai + replay to the running Collector.

Run: uv run python docs/evidence/M1.3/smoke.py <wildchat shard parquet>
Service name traffic-smoke and id source smoke-m1.3 keep these spans apart from a real replay.
Usage is 0/0: tiktoken rebuild is M1.2 (traffic.usage), not on this branch.
"""

import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime

import pyarrow.parquet as pq
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

import genai
from traffic.replay import replay

N_TURNS = 10
COLUMNS = ["conversation_hash", "model", "conversation", "language", "country"]


@dataclass(frozen=True)
class Message:
    role: str
    content: str


@dataclass(frozen=True)
class Usage:
    input_tokens: int
    output_tokens: int


@dataclass(frozen=True)
class Turn:
    turn_identifier: int
    conversation_hash: str
    model: str
    timestamp: datetime
    country: str | None
    language: str
    toxic: bool
    redacted: bool
    turn_index: int
    history: tuple[Message, ...]
    reply: str


def first_turns(path: str) -> list[Turn]:
    rows = pq.ParquetFile(path).read_row_group(0, columns=COLUMNS).to_pylist()
    out = []
    for row in rows:
        history: list[Message] = []
        msgs = row["conversation"]
        for index, (user, assistant) in enumerate(zip(msgs[::2], msgs[1::2], strict=True), 1):
            history.append(Message("user", user["content"]))
            turn = Turn(
                assistant["turn_identifier"],
                row["conversation_hash"],
                row["model"],
                assistant["timestamp"],
                row["country"],
                assistant["language"],
                assistant["toxic"],
                assistant["redacted"],
                index,
                tuple(history),
                assistant["content"],
            )
            out.append(turn)
            history.append(Message("assistant", assistant["content"]))
        if len(out) >= N_TURNS:
            break
    return sorted(out[:N_TURNS], key=lambda t: (t.timestamp, t.turn_identifier))


def stream_length() -> str:
    cmd = ["docker", "exec", "ltw-rabbitmq", "rabbitmqctl", "list_queues", "name", "messages"]
    lines = subprocess.run(cmd, capture_output=True, text=True, check=True).stdout.splitlines()
    return next(line for line in lines if line.startswith("otlp_spans"))


def main() -> int:
    turns = first_turns(sys.argv[1])
    print("before", stream_length())
    producer = genai.setup(
        "traffic-smoke", OTLPSpanExporter(), id_source="smoke-m1.3", replay_run="smoke-M1.3"
    )
    stats = replay(turns, 1e6, producer, lambda history, reply: Usage(0, 0))
    print(
        f"turns_sent={stats.sent} spans_dropped={stats.spans_dropped} "
        f"export_failures={stats.export_failures}"
    )
    print("first turn", turns[0].turn_identifier, turns[0].timestamp.isoformat())
    print("last turn ", turns[-1].turn_identifier, turns[-1].timestamp.isoformat())
    return 0


if __name__ == "__main__":
    sys.exit(main())
