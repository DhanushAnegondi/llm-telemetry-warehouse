"""Download the public datasets into data/raw. Rerun safe: a file with the remote size is kept."""

import shutil
import sys
import urllib.request
from pathlib import Path

WILDCHAT = "https://huggingface.co/datasets/allenai/WildChat-1M/resolve/main"
HELPSTEER2 = "https://huggingface.co/datasets/nvidia/HelpSteer2/resolve/main"


def targets(raw: Path) -> list[tuple[str, Path]]:
    shards = [f"train-{i:05d}-of-00014.parquet" for i in range(14)]
    return [(f"{WILDCHAT}/data/{s}", raw / "wildchat" / s) for s in shards] + [
        (f"{HELPSTEER2}/{f}", raw / "helpsteer2" / f)
        for f in ("train.jsonl.gz", "validation.jsonl.gz")
    ]


def remote_size(url: str) -> int:
    with urllib.request.urlopen(urllib.request.Request(url, method="HEAD")) as r:
        return int(r.headers["Content-Length"])


def download(url: str, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".part")
    with urllib.request.urlopen(url) as r, tmp.open("wb") as f:
        shutil.copyfileobj(r, f)
    tmp.replace(path)


def fetch(items: list[tuple[str, Path]]) -> None:
    for url, path in items:
        if path.exists() and path.stat().st_size == remote_size(url):
            print(f"kept {path}")
            continue
        print(f"get  {url}", flush=True)
        download(url, path)


if __name__ == "__main__":
    fetch(targets(Path(sys.argv[1] if len(sys.argv) > 1 else "data/raw")))
