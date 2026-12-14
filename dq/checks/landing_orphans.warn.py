import os
from pathlib import Path

from dqkit import Skip

ROOTS = {"spans": "LTW_LAKE", "payloads": "LTW_PAYLOADS"}


def check(conn):
    roots = {kind: Path(os.environ[env]) for kind, env in ROOTS.items() if os.environ.get(env)}
    if not roots:
        raise Skip("LTW_LAKE and LTW_PAYLOADS are not set")
    out = []
    for kind, root in roots.items():
        listed = {
            path
            for (path,) in conn.execute(
                "select path from ops.landing_file where kind = %s", (kind,)
            ).fetchall()
        }
        on_disk = {str(p.relative_to(root)) for p in (root / kind).rglob("*.parquet")}
        out += [
            {"rule_id": "manifest_file_missing", "kind": kind, "path": p}
            for p in sorted(listed - on_disk)
        ]
        out += [
            {"rule_id": "file_not_in_manifest", "kind": kind, "path": p}
            for p in sorted(on_disk - listed)
        ]
    return out
