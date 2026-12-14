"""Immutable dataset versions: $LTW_EVALS/datasets/{dataset}/v{n}/items.parquet + manifest.json."""

import hashlib
import json
import re
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from evals import Item
from telemetry.pii import scan

SCHEMA = pa.schema(
    [
        ("item_id", pa.string()),
        ("trace_id", pa.binary(16)),
        ("stratum", pa.string()),
        ("feature", pa.string()),
        ("model", pa.string()),
        ("language", pa.string()),
        ("turn_index", pa.int32()),
        ("messages_json", pa.string()),
        ("reference_output_json", pa.string()),
        ("minhash_cluster", pa.int32()),
    ]
)


@dataclass(frozen=True)
class DatasetVersion:
    dataset: str
    version: int
    sha256: str
    path: str
    n_items: int


def parquet_bytes(items: list[Item]) -> bytes:
    rows = [asdict(i) for i in sorted(items, key=lambda i: i.item_id)]
    buf = pa.BufferOutputStream()
    pq.write_table(pa.Table.from_pylist(rows, schema=SCHEMA), buf)
    return buf.getvalue().to_pybytes()


def max_version(conn, dataset: str) -> int:
    """Highest version ever registered, deleted rows included, so a number is never reused."""
    (v,) = conn.execute(
        "select coalesce(max(version), 0) from eval.dataset_version where dataset = %s",
        (dataset,),
    ).fetchone()
    return v


def freeze(
    items: list[Item],
    dataset: str,
    root: Path,
    meta: dict,
    pats: list[re.Pattern[str]],
    floor: int = 0,
) -> DatasetVersion:
    """Write a new version, or return the latest one when its file hash is the same.

    meta carries `sampler` and `source_window` for the manifest. Files are written once:
    a temp directory, then a rename to v{n}; an existing v{n} is never touched. floor is
    max_version(): the new number is above every registered one. path is relative to root.
    """
    if not items:
        raise ValueError("refusing to freeze an empty dataset")
    texts = (t for i in items for t in (i.messages_json, i.reference_output_json))
    hits = sum(scan(t, pats)[1] for t in texts)
    if hits:
        raise ValueError(f"leak scan found {hits} pattern hits: redact before freezing")
    data = parquet_bytes(items)
    digest = hashlib.sha256(data).hexdigest()
    base = Path(root) / "datasets" / dataset
    versions = sorted(int(p.name[1:]) for p in base.glob("v*") if p.name[1:].isdigit())
    last = versions[-1] if versions else None
    if last is not None and last >= floor:
        manifest = json.loads((base / f"v{last}" / "manifest.json").read_text())
        if manifest["sha256"] == digest:
            return DatasetVersion(dataset, last, digest, _rel(dataset, last), len(items))
    version = max(last or 0, floor) + 1
    final = base / f"v{version}"
    if final.exists():
        raise FileExistsError(f"{final} exists: versions are immutable")
    base.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(dir=base, prefix=f".v{version}-"))
    (tmp / "items.parquet").write_bytes(data)
    manifest = {
        "dataset": dataset,
        "version": version,
        "n_items": len(items),
        "sha256": digest,
        **meta,
        "parent_version": last,
    }
    (tmp / "manifest.json").write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n")
    tmp.rename(final)
    return DatasetVersion(dataset, version, digest, _rel(dataset, version), len(items))


def _rel(dataset: str, version: int) -> str:
    return f"datasets/{dataset}/v{version}/items.parquet"


def record(conn, dv: DatasetVersion, meta: dict) -> None:
    """One eval.dataset_version row; a second call for the same version must carry the same hash."""
    conn.execute(
        "insert into eval.dataset_version"
        " (dataset, version, path, sha256, n_items, sampler, source_window, parent_version)"
        " values (%s, %s, %s, %s, %s, %s, tstzrange(%s, %s), %s)"
        " on conflict (dataset, version) do nothing",
        (
            dv.dataset,
            dv.version,
            dv.path,
            dv.sha256,
            dv.n_items,
            json.dumps(meta["sampler"]),
            *meta["source_window"],
            dv.version - 1 or None,
        ),
    )
    (stored,) = conn.execute(
        "select sha256 from eval.dataset_version where dataset = %s and version = %s",
        (dv.dataset, dv.version),
    ).fetchone()
    if stored != dv.sha256:
        raise ValueError(f"{dv.dataset} v{dv.version} is registered with sha256 {stored}")
