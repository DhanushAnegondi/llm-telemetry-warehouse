from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

COLUMNS = [
    "conversation_hash",
    "model",
    "timestamp",
    "language",
    "country",
    "redacted",
    "toxic",
    "conversation",
]


MAX_CONVERSATION_SPAN = timedelta(days=35)


class NoShards(Exception): ...


@dataclass(frozen=True, slots=True)
class Message:
    role: str
    content: str


@dataclass(frozen=True, slots=True)
class Turn:
    turn_identifier: int
    conversation_hash: str
    model: str
    event_time: datetime
    turn_index: int
    history: tuple[Message, ...]
    reply: str
    language: str | None
    country: str | None
    redacted: bool
    toxic: bool


def month_bounds(month: str) -> tuple[datetime, datetime]:
    year, mon = (int(part) for part in month.split("-"))
    start = datetime(year, mon, 1, tzinfo=UTC)
    end = datetime(year + mon // 12, mon % 12 + 1, 1, tzinfo=UTC)
    return start, end


def overlapping_row_groups(shard: pq.ParquetFile, start: datetime, last: datetime) -> Iterator[int]:
    meta = shard.metadata
    column = next(i for i in range(meta.num_columns) if meta.schema.column(i).path == "timestamp")
    for index in range(meta.num_row_groups):
        stats = meta.row_group(index).column(column).statistics
        if stats is None or not stats.has_min_max or (stats.max >= start and stats.min < last):
            yield index


def conversation_turns(row: dict, start: datetime, end: datetime) -> Iterator[Turn]:
    raw = row["conversation"]
    messages = tuple(Message(m["role"], m["content"]) for m in raw)
    for index in range(0, len(raw) - 1, 2):
        user, assistant = raw[index], raw[index + 1]
        if (user["role"], assistant["role"]) != ("user", "assistant"):
            raise ValueError(f"conversation {row['conversation_hash']} breaks user/assistant order")
        event_time = assistant["timestamp"]
        if start <= event_time < end:
            yield Turn(
                turn_identifier=assistant["turn_identifier"],
                conversation_hash=row["conversation_hash"],
                model=row["model"],
                event_time=event_time,
                turn_index=index // 2 + 1,
                history=messages[: index + 1],
                reply=assistant["content"],
                language=row["language"],
                country=row["country"],
                redacted=row["redacted"],
                toxic=row["toxic"],
            )


def turns(month: str, root: Path) -> Iterator[Turn]:
    start, end = month_bounds(month)
    last = end + MAX_CONVERSATION_SPAN
    window = (
        pa.scalar(start, pa.timestamp("us", tz="UTC")),
        pa.scalar(last, pa.timestamp("us", tz="UTC")),
    )
    shards = sorted((root / "wildchat").glob("*.parquet"))
    if not shards:
        raise NoShards(
            f"no parquet shards in {root / 'wildchat'}: --root is the folder holding wildchat/"
        )
    found: list[Turn] = []
    for path in shards:
        shard = pq.ParquetFile(path)
        for group in overlapping_row_groups(shard, start, last):
            table = shard.read_row_group(group, columns=COLUMNS)
            stamp = table["timestamp"]
            table = table.filter(
                pc.and_(pc.greater_equal(stamp, window[0]), pc.less(stamp, window[1]))
            )
            for row in table.to_pylist():
                found.extend(conversation_turns(row, start, end))
    found.sort(key=lambda t: (t.event_time, t.turn_identifier))
    return iter(found)
