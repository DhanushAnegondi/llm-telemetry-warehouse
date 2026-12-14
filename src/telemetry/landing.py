import os
import secrets
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from telemetry.otlp import PayloadRow, SpanRow

NS_HOUR = 3_600_000_000_000
WM_SLACK_NS = 300_000_000_000
END_OF_RUN = "ltw.end_of_run"
FILE_PREFIX = "otlp_spans"


def _schema(*fields: tuple[str, pa.DataType, bool]) -> pa.Schema:
    return pa.schema([pa.field(name, kind, nullable=null) for name, kind, null in fields])


SPAN_SCHEMA = _schema(
    ("stream_offset", pa.int64(), False),
    ("trace_id", pa.binary(16), False),
    ("span_id", pa.binary(8), False),
    ("parent_span_id", pa.binary(8), True),
    ("name", pa.string(), False),
    ("kind", pa.int8(), False),
    ("start_ns", pa.int64(), False),
    ("end_ns", pa.int64(), False),
    ("status_code", pa.int8(), False),
    ("source", pa.string(), False),
    ("replay_run", pa.string(), True),
    ("schema_url", pa.string(), False),
    ("operation", pa.string(), True),
    ("provider", pa.string(), True),
    ("request_model", pa.string(), True),
    ("response_model", pa.string(), True),
    ("response_id", pa.string(), True),
    ("input_tokens", pa.int64(), True),
    ("output_tokens", pa.int64(), True),
    ("cache_read_tokens", pa.int64(), True),
    ("cache_write_tokens", pa.int64(), True),
    ("conversation_id", pa.string(), True),
    ("feature", pa.string(), True),
    ("tenant", pa.string(), True),
    ("prompt_version", pa.string(), True),
    ("turn_index", pa.int32(), True),
    ("language", pa.string(), True),
    ("toxic", pa.bool_(), True),
    ("redacted", pa.bool_(), True),
    ("usage_source", pa.string(), True),
    ("payload_kept", pa.bool_(), False),
    ("content_bytes", pa.int64(), False),
    ("attrs_json", pa.string(), False),
)
PAYLOAD_SCHEMA = _schema(
    ("stream_offset", pa.int64(), False),
    ("trace_id", pa.binary(16), False),
    ("span_id", pa.binary(8), False),
    ("source", pa.string(), False),
    ("attr", pa.string(), False),
    ("content_json", pa.string(), False),
    ("pii_hits", pa.int32(), False),
)


@dataclass(frozen=True, slots=True)
class Roots:
    lake: Path
    payloads: Path


@dataclass(frozen=True, slots=True)
class LandedFile:
    kind: str
    source: str
    path: str
    first: int
    last: int
    event_hour: datetime
    rows: int
    bytes: int
    wm_end_ns: int
    eor_ns: int | None


def _write(root: Path, rel: Path, rows: list, schema: pa.Schema) -> int:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    table = pa.table({n: [getattr(r, n) for r in rows] for n in schema.names}, schema=schema)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp")
    pq.write_table(table, tmp, compression="zstd")
    with tmp.open("rb") as f:
        os.fsync(f.fileno())
    os.replace(tmp, path)
    return path.stat().st_size


def write_files(
    spans: list[SpanRow],
    payloads: list[PayloadRow],
    roots: Roots,
    first: int,
    last: int,
    landed_at_ns: int,
) -> list[LandedFile]:
    by_hour: dict[tuple[str, int], list[SpanRow]] = defaultdict(list)
    for s in spans:
        by_hour[(s.start_ns // NS_HOUR, s.source)].append(s)
    payloads_by_hour: dict[tuple[str, int], list[PayloadRow]] = defaultdict(list)
    for p in payloads:
        payloads_by_hour[(p.start_ns // NS_HOUR, p.source)].append(p)
    files = []
    name = f"{FILE_PREFIX}-{first:015d}-{last:015d}.parquet"
    for (hour_n, source), rows in sorted(by_hour.items()):
        hour = datetime.fromtimestamp(hour_n * 3600, UTC)
        wm = max(min(r.end_ns, landed_at_ns + WM_SLACK_NS) for r in rows)
        eor = max(
            (min(r.end_ns, landed_at_ns + WM_SLACK_NS) for r in rows if r.name == END_OF_RUN),
            default=None,
        )
        part = Path(f"source={source}", f"event_date={hour:%Y-%m-%d}", f"hour={hour:%H}", name)
        for kind, root, kind_rows, schema in (
            ("spans", roots.lake, rows, SPAN_SCHEMA),
            ("payloads", roots.payloads, payloads_by_hour[(hour_n, source)], PAYLOAD_SCHEMA),
        ):
            if kind_rows:
                rel = Path(kind) / part
                size = _write(root, rel, kind_rows, schema)
                files.append(
                    LandedFile(
                        kind,
                        source,
                        rel.as_posix(),
                        first,
                        last,
                        hour,
                        len(kind_rows),
                        size,
                        wm,
                        eor,
                    )
                )
    return files
