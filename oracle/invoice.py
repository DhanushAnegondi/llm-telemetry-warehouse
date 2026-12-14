#!/usr/bin/env python3
"""Independent February 2024 OpenAI invoice oracle over raw WildChat-1M Parquet shards.

Uses only Python stdlib, pyarrow, and tiktoken. Reads no pipeline code.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import resource
import sys
import time
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import pyarrow.parquet as pq
import tiktoken

ENCODING_NAME = "cl100k_base"
TOKENS_PER_MESSAGE = 3
TOKENS_REPLY_PRIMING = 3


@dataclass(frozen=True)
class ModelPrice:
    provider: str
    model: str
    input_per_1k: Decimal
    output_per_1k: Decimal
    price_source: str


# Published OpenAI prices (USD per 1K tokens) from docs/sources/openai-prices.md
PINNED_PRICES: tuple[ModelPrice, ...] = (
    ModelPrice("openai", "gpt-4-1106-preview", Decimal("0.01"), Decimal("0.03"), "oa-5"),
    ModelPrice("openai", "gpt-3.5-turbo-0613", Decimal("0.0015"), Decimal("0.002"), "oa-3"),
    ModelPrice("openai", "gpt-3.5-turbo-0125", Decimal("0.0005"), Decimal("0.0015"), "oa-6"),
)
PINNED_BY_MODEL: dict[str, ModelPrice] = {p.model: p for p in PINNED_PRICES}


@dataclass
class ModelTotals:
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0


def parse_utc(value: str) -> dt.datetime:
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    parsed = dt.datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.UTC)
    return parsed.astimezone(dt.UTC)


def find_msg_timestamp_col(pf: pq.ParquetFile) -> int | None:
    if pf.metadata.num_row_groups == 0:
        return None
    rg0 = pf.metadata.row_group(0)
    for i in range(pf.metadata.num_columns):
        path = rg0.column(i).path_in_schema
        if path.startswith("conversation.") and path.endswith(".timestamp"):
            return i
    return None


def compute_invoice(
    raw_dir: Path,
    start: dt.datetime,
    end: dt.datetime,
) -> tuple[dict[str, ModelTotals], dict[str, int], dict[str, int]]:
    shards = sorted(raw_dir.glob("*.parquet"))
    if not shards:
        raise FileNotFoundError(f"No parquet shards found under {raw_dir}")

    enc = tiktoken.get_encoding(ENCODING_NAME)
    role_tokens_cache: dict[str, int] = {}

    def role_tok(role: str) -> int:
        tok = role_tokens_cache.get(role)
        if tok is None:
            tok = len(enc.encode(role, disallowed_special=()))
            role_tokens_cache[role] = tok
        return tok

    totals: dict[str, ModelTotals] = {p.model: ModelTotals() for p in PINNED_PRICES}
    other_models: dict[str, int] = defaultdict(int)
    stats = {
        "shards_total": len(shards),
        "shards_scanned": 0,
        "row_groups_total": 0,
        "row_groups_scanned": 0,
        "conversations_matched": 0,
    }

    for shard_path in shards:
        pf = pq.ParquetFile(shard_path)
        meta = pf.metadata
        stats["row_groups_total"] += meta.num_row_groups
        ts_col_idx = find_msg_timestamp_col(pf)
        shard_used = False

        for rg in range(meta.num_row_groups):
            if ts_col_idx is not None:
                col_stats = meta.row_group(rg).column(ts_col_idx).statistics
                if col_stats is not None and col_stats.has_min_max:
                    if col_stats.max < start or col_stats.min >= end:
                        continue

            if not shard_used:
                stats["shards_scanned"] += 1
                shard_used = True
            stats["row_groups_scanned"] += 1

            table = pf.read_row_group(rg, columns=["model", "conversation"])
            models = table["model"].to_pylist()
            convs = table["conversation"].to_pylist()

            for model, conv in zip(models, convs, strict=True):
                if not conv:
                    continue

                # Find last assistant turn in [start, end) before tokenizing anything
                last_match = -1
                for idx, msg in enumerate(conv):
                    if msg["role"] != "assistant":
                        continue
                    ts = msg["timestamp"]
                    if ts is not None and start <= ts < end:
                        last_match = idx

                if last_match < 0:
                    continue

                stats["conversations_matched"] += 1
                if model not in PINNED_BY_MODEL:
                    for idx in range(last_match + 1):
                        msg = conv[idx]
                        if msg["role"] == "assistant":
                            ts = msg["timestamp"]
                            if ts is not None and start <= ts < end:
                                other_models[str(model)] += 1
                    continue

                agg = totals[model]
                prefix_tokens = 0
                for idx in range(last_match + 1):
                    msg = conv[idx]
                    role = msg["role"] or ""
                    content = msg["content"] or ""
                    c_tok = len(enc.encode(content, disallowed_special=()))

                    if role == "assistant":
                        ts = msg["timestamp"]
                        if ts is not None and start <= ts < end:
                            agg.calls += 1
                            agg.input_tokens += prefix_tokens + TOKENS_REPLY_PRIMING
                            agg.output_tokens += c_tok

                    prefix_tokens += TOKENS_PER_MESSAGE + role_tok(role) + c_tok

            del table, models, convs

    return totals, dict(sorted(other_models.items())), stats


def model_cost_usd(agg: ModelTotals, price: ModelPrice) -> Decimal:
    return (
        Decimal(agg.input_tokens) * price.input_per_1k
        + Decimal(agg.output_tokens) * price.output_per_1k
    ) / Decimal(1000)


def write_csv(out_path: Path, totals: dict[str, ModelTotals]) -> tuple[list[list[str]], Decimal]:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    header = [
        "provider",
        "model",
        "calls",
        "input_tokens",
        "output_tokens",
        "cached_input_tokens",
        "cost_usd",
        "price_source",
    ]
    rows: list[list[str]] = []
    total_cost = Decimal("0")
    for price in PINNED_PRICES:
        agg = totals[price.model]
        cost = model_cost_usd(agg, price)
        total_cost += cost
        rows.append(
            [
                price.provider,
                price.model,
                str(agg.calls),
                str(agg.input_tokens),
                str(agg.output_tokens),
                "0",
                format(cost, "f"),
                price.price_source,
            ]
        )

    tmp_path = out_path.with_suffix(out_path.suffix + ".tmp")
    with tmp_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)
    tmp_path.replace(out_path)
    return rows, total_cost


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Independent WildChat-1M OpenAI invoice oracle.")
    parser.add_argument(
        "--raw-dir",
        type=Path,
        default=Path("data/raw/wildchat"),
        help="Directory containing WildChat parquet shards.",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("data/invoice/openai-2024-02.csv"),
        help="Output CSV path (pass --no-write to skip writing CSV).",
    )
    parser.add_argument(
        "--no-write",
        action="store_true",
        help="Compute and print summary without writing the CSV.",
    )
    parser.add_argument(
        "--start",
        default="2024-02-01T00:00:00Z",
        help="Window start (inclusive, UTC ISO-8601).",
    )
    parser.add_argument(
        "--end",
        default="2024-03-01T00:00:00Z",
        help="Window end (exclusive, UTC ISO-8601).",
    )
    args = parser.parse_args(argv)

    start = parse_utc(args.start)
    end = parse_utc(args.end)
    t0 = time.monotonic()
    totals, other_models, stats = compute_invoice(args.raw_dir, start, end)
    elapsed = time.monotonic() - t0
    peak_rss_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0

    total_calls = sum(t.calls for t in totals.values())
    total_in = sum(t.input_tokens for t in totals.values())
    total_out = sum(t.output_tokens for t in totals.values())
    total_cost = Decimal("0")

    print(f"window: [{start.isoformat()}, {end.isoformat()})")
    print(
        f"scanned: {stats['shards_scanned']}/{stats['shards_total']} shards, "
        f"{stats['row_groups_scanned']}/{stats['row_groups_total']} row groups, "
        f"{stats['conversations_matched']} matching conversations"
    )
    print(
        "provider,model,calls,input_tokens,output_tokens,cached_input_tokens,cost_usd,price_source"
    )
    if not args.no_write:
        rows, total_cost = write_csv(args.out, totals)
        for row in rows:
            print(",".join(row))
        digest = sha256_file(args.out)
        print(f"csv_path: {args.out}")
        print(f"csv_sha256: {digest}")
    else:
        for price in PINNED_PRICES:
            agg = totals[price.model]
            cost = model_cost_usd(agg, price)
            total_cost += cost
            print(
                f"{price.provider},{price.model},{agg.calls},{agg.input_tokens},"
                f"{agg.output_tokens},0,{format(cost, 'f')},{price.price_source}"
            )

    print(
        f"totals: calls={total_calls} input_tokens={total_in} "
        f"output_tokens={total_out} cost_usd={format(total_cost, 'f')}"
    )
    if other_models:
        print(f"other_models: {other_models}")
    else:
        print("other_models: none (0 calls)")
    print(f"runtime_s: {elapsed:.2f}")
    print(f"peak_rss_mb: {peak_rss_mb:.1f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
