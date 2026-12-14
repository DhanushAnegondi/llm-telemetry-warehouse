import hashlib
import json
import os
from pathlib import Path

from dqkit import Skip

CHUNK = 1 << 20


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(CHUNK):
            digest.update(block)
    return digest.hexdigest()


def check(conn):
    root = os.environ.get("LTW_EVALS")
    if not root:
        raise Skip("LTW_EVALS is not set")
    versions = conn.execute(
        "select dataset, version, path, sha256 from eval.dataset_version"
        " where deleted_at is null order by dataset, version"
    ).fetchall()
    if not versions:
        raise Skip("eval.dataset_version has no live versions")
    out = []
    for dataset, version, path, stored in versions:
        file = Path(root) / path
        key = {"dataset": dataset, "version": version}
        if not file.is_file():
            out.append({"rule_id": "dataset_file_missing", **key, "path": path})
            continue
        actual = sha256(file)
        if actual != stored:
            out.append({"rule_id": "sha256_changed", **key, "stored": stored, "actual": actual})
        manifest = file.parent / "manifest.json"
        if manifest.is_file() and json.loads(manifest.read_text()).get("sha256") != stored:
            out.append({"rule_id": "manifest_sha_differs", **key, "stored": stored})
    return out
