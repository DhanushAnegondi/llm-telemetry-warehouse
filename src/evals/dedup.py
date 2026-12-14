"""Near-duplicate removal: MinHash over the user text, LSH banding, Jaccard check (es-4, es-5).

Stdlib only (datasketch is not a dependency). One 64-bit blake2b hash per shingle, then
num_perm universal hashes (a * x + b) mod (2^61 - 1) stand in for the permutations.
"""

import hashlib
import json
import random
import unicodedata
from collections import defaultdict
from dataclasses import replace

from evals import Item

PRIME = (1 << 61) - 1
ROWS = 4  # rows per band: a pair at Jaccard 0.8 is a candidate with p = 1 - (1 - 0.8^4)^32


def user_text(messages_json: str) -> str:
    msgs = json.loads(messages_json)
    return "\n".join(
        p.get("content", "")
        for m in msgs
        if m.get("role") == "user"
        for p in m.get("parts", [])
        if p.get("type") == "text"
    )


def shingles(text: str) -> set[str]:
    """Word 3-grams, or character 5-grams when the text has no spaces (design section 10)."""
    t = unicodedata.normalize("NFKC", text).lower()
    words = t.split()
    if len(words) > 1:
        return {" ".join(words[i : i + 3]) for i in range(max(1, len(words) - 2))}
    return {t[i : i + 5] for i in range(max(1, len(t) - 4))}


def signature(sh: set[str], coeffs: list[tuple[int, int]]) -> tuple[int, ...]:
    hs = [int.from_bytes(hashlib.blake2b(s.encode(), digest_size=8).digest()) for s in sh]
    return tuple(min((a * x + b) % PRIME for x in hs) for a, b in coeffs)


def dedup(items: list[Item], threshold: float = 0.8, num_perm: int = 128) -> list[Item]:
    """Keep the first item of each near-duplicate cluster, in input order.

    Callers pass items sorted by (start_at, trace_id) so the earliest survives.
    """
    rng = random.Random(num_perm)  # fixed coefficients: same input, same clusters
    coeffs = [(rng.randrange(1, PRIME), rng.randrange(PRIME)) for _ in range(num_perm)]
    sigs = [signature(shingles(user_text(i.messages_json)), coeffs) for i in items]
    parent = list(range(len(items)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    buckets: dict[tuple, list[int]] = defaultdict(list)
    for i, sig in enumerate(sigs):
        for band in range(0, num_perm, ROWS):
            buckets[(band, sig[band : band + ROWS])].append(i)
    for members in buckets.values():
        for n, j in enumerate(members):
            for i in members[:n]:
                ri, rj = root(i), root(j)
                if ri == rj:
                    continue
                same = sum(x == y for x, y in zip(sigs[i], sigs[j], strict=True)) / num_perm
                if same >= threshold:
                    parent[max(ri, rj)] = min(ri, rj)  # the root is the earliest index

    kept: list[Item] = []
    for i, item in enumerate(items):
        if root(i) == i:
            kept.append(replace(item, minhash_cluster=len(kept)))
    return kept
