import gzip
import hashlib
import json
import random
import sys
from collections import defaultdict
from pathlib import Path

LABEL_SET = "hs2-val-300-s1"
THRESHOLD = 3


def binary_labels(row: dict) -> dict[str, bool]:
    return {
        "answers_request": row["helpfulness"] >= THRESHOLD,
        "correct": row["correctness"] >= THRESHOLD,
        "coherent": row["coherence"] >= THRESHOLD,
    }


def allocation(sizes: dict[int, int], n: int) -> dict[int, int]:
    total = sum(sizes.values())
    base = {h: n * size // total for h, size in sizes.items()}
    by_remainder = sorted(sizes, key=lambda h: (-(n * sizes[h] % total), h))
    for h in by_remainder[: n - sum(base.values())]:
        base[h] += 1
    return base


def stratified_sample(rows: list[dict], n: int, seed: str) -> list[dict]:
    strata: dict[int, list[int]] = defaultdict(list)
    for index, row in enumerate(rows):
        strata[row["helpfulness"]].append(index)
    take = allocation({h: len(ix) for h, ix in strata.items()}, n)
    chosen: list[int] = []
    for h, ix in strata.items():
        chosen += random.Random(f"{seed}:{h}").sample(ix, take[h])
    return [rows[i] for i in sorted(chosen)]


def item(row: dict) -> dict:
    digest = hashlib.sha256(f"{row['prompt']}\x00{row['response']}".encode()).hexdigest()
    return {"item_id": digest[:32], **row, **binary_labels(row)}


def main(src: Path, dest: Path) -> None:
    with gzip.open(src, "rt", encoding="utf-8") as f:
        rows = [json.loads(line) for line in f]
    picked = [item(r) for r in stratified_sample(rows, 300, LABEL_SET)]
    dest.parent.mkdir(parents=True, exist_ok=True)
    lines = (json.dumps(r, sort_keys=True, ensure_ascii=False) for r in picked)
    dest.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{dest}: {len(picked)} rows")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
