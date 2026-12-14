import hashlib
from datetime import date
from decimal import Decimal

import pyarrow as pa
import pytest

from telemetry import daily

DAY = date(2024, 2, 17)
LAST_HOUR_CLOSED_NS = (1_708_214_400 + 3600 + 180) * 10**9
DEC = pa.decimal128(38, 12)


def test_day_is_complete_when_its_last_hour_is_two_hours_and_three_minutes_old():
    assert daily.day_complete(LAST_HOUR_CLOSED_NS, None, DAY)
    assert not daily.day_complete(LAST_HOUR_CLOSED_NS - 1, None, DAY)


def test_an_idle_source_completes_the_day_at_once():
    w = 1_708_150_000 * 10**9
    assert daily.day_complete(w, w, DAY)
    assert daily.day_complete(w, w + 1, DAY)
    assert not daily.day_complete(w, w - 1, DAY)


def test_price_hash_is_twelve_hex_of_sorted_compact_json():
    expected = hashlib.sha256(b'[{"a":"x","b":1}]').hexdigest()[:12]
    assert daily.price_hash([{"b": 1, "a": "x"}]) == expected
    assert daily.price_hash([{"b": 2, "a": "x"}]) != expected


def test_run_id_is_file_id_dash_price_hash():
    assert daily.parse_run("30-3f9a1c0b7e42") == (30, "3f9a1c0b7e42")
    with pytest.raises(ValueError):
        daily.parse_run("30")


def test_rollup_counts_distinct_traces_sums_tokens_and_counts_null_cost_as_unpriced():
    def row(trace, span, feature, i, o, cr, cw, cost):
        return dict(
            trace_id=trace,
            span_id=span,
            feature=feature,
            tenant="t",
            prompt_version="v",
            trace_model="m",
            input_tokens=i,
            output_tokens=o,
            cache_read_tokens=cr,
            cache_write_tokens=cw,
            cost_usd=None if cost is None else Decimal(cost),
        )

    table = pa.Table.from_pylist(
        [
            row(b"t1", b"s1", "a", 10, 1, 0, 0, "0.5"),
            row(b"t1", b"s2", "a", 20, 2, 5, 1, "0.25"),
            row(b"t2", b"s3", "a", 30, 3, 0, 0, None),
            row(b"t3", b"s4", "b", 1, 1, 0, 0, "0.000001"),
        ],
        schema=pa.schema(
            [
                ("trace_id", pa.binary()),
                ("span_id", pa.binary()),
                ("feature", pa.string()),
                ("tenant", pa.string()),
                ("prompt_version", pa.string()),
                ("trace_model", pa.string()),
                ("input_tokens", pa.int64()),
                ("output_tokens", pa.int64()),
                ("cache_read_tokens", pa.int64()),
                ("cache_write_tokens", pa.int64()),
                ("cost_usd", DEC),
            ]
        ),
    )
    assert daily.rollup(table) == {
        ("a", "t", "v", "m"): (2, 3, 60, 6, 5, 1, Decimal("0.75"), 1),
        ("b", "t", "v", "m"): (1, 1, 1, 1, 0, 0, Decimal("0.000001"), 0),
    }
