from datetime import UTC, datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from traffic.wildchat import Turn, turns


def at(day: int, hour: int, minute: int, month: int = 2) -> datetime:
    return datetime(2024, month, day, hour, minute, tzinfo=UTC)


def conversation(first_id: int, stamps: list[datetime]) -> dict:
    messages = []
    for i, stamp in enumerate(stamps):
        for role, ts in (("user", None), ("assistant", stamp)):
            messages.append(
                {
                    "content": f"{role}{i}c{first_id}",
                    "role": role,
                    "timestamp": ts,
                    "turn_identifier": first_id + i,
                }
            )
    return {
        "conversation_hash": f"h{first_id}",
        "model": "gpt-4-1106-preview",
        "timestamp": stamps[-1],
        "turn": len(stamps),
        "language": "English",
        "country": "Peru",
        "redacted": False,
        "toxic": False,
        "conversation": messages,
    }


MESSAGE = pa.struct(
    [
        ("content", pa.string()),
        ("role", pa.string()),
        ("timestamp", pa.timestamp("us", tz="UTC")),
        ("turn_identifier", pa.int64()),
    ]
)
SCHEMA = pa.schema(
    [
        ("conversation_hash", pa.string()),
        ("model", pa.string()),
        ("timestamp", pa.timestamp("us", tz="UTC")),
        ("turn", pa.int64()),
        ("language", pa.string()),
        ("country", pa.string()),
        ("redacted", pa.bool_()),
        ("toxic", pa.bool_()),
        ("conversation", pa.list_(MESSAGE)),
    ]
)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    rows = [
        conversation(100, [at(10, 10, 0), at(10, 10, 5)]),
        conversation(5, [at(10, 10, 0)]),
        conversation(300, [at(1, 23, 59, month=1), at(1, 0, 1)]),
        conversation(400, [at(1, 0, 0, month=3)]),
        conversation(500, [at(20, 0, 0, month=1)]),
        conversation(600, [at(29, 23, 0), at(1, 0, 0, month=3)]),
    ]
    shard = tmp_path / "wildchat"
    shard.mkdir()
    table = pa.Table.from_pylist(rows, schema=SCHEMA)
    pq.write_table(table, shard / "train-00000-of-00001.parquet", row_group_size=2)
    return tmp_path


def test_turns_are_the_february_event_time_calls_in_order(root: Path):
    got = [(t.turn_identifier, t.event_time) for t in turns("2024-02", root)]
    assert got == [
        (301, at(1, 0, 1)),
        (5, at(10, 10, 0)),
        (100, at(10, 10, 0)),
        (101, at(10, 10, 5)),
        (600, at(29, 23, 0)),
    ]


def test_second_turn_carries_the_full_history_and_reply(root: Path):
    by_id = {t.turn_identifier: t for t in turns("2024-02", root)}
    second = by_id[101]
    assert [(m.role, m.content) for m in second.history] == [
        ("user", "user0c100"),
        ("assistant", "assistant0c100"),
        ("user", "user1c100"),
    ]
    assert second.reply == "assistant1c100"
    assert (second.turn_index, second.model, second.language) == (
        2,
        "gpt-4-1106-preview",
        "English",
    )
    assert (second.conversation_hash, second.country, second.redacted) == ("h100", "Peru", False)


def test_turn_that_started_in_january_keeps_its_history(root: Path):
    late = next(t for t in turns("2024-02", root) if t.turn_identifier == 301)
    assert late.turn_index == 2
    assert len(late.history) == 3


def test_turn_is_frozen(root: Path):
    first: Turn = next(iter(turns("2024-02", root)))
    with pytest.raises(AttributeError):
        first.reply = "x"  # type: ignore[misc]


def test_conversation_ending_in_march_yields_only_its_february_turn(root: Path):
    ids = [t.turn_identifier for t in turns("2024-02", root)]
    assert 600 in ids
    assert 601 not in ids


def test_row_groups_without_statistics_are_read_not_skipped(root: Path):
    shard = root / "wildchat" / "train-00000-of-00001.parquet"
    table = pq.read_table(shard)
    pq.write_table(table, shard, row_group_size=2, write_statistics=False)
    assert [t.turn_identifier for t in turns("2024-02", root)] == [301, 5, 100, 101, 600]
