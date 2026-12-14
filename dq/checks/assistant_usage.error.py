import json
import os
from collections import Counter
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from dqkit import Skip

TOLERANCE = Decimal("0.02")
MTOK = Decimal(1_000_000)


def check(conn):
    root = os.environ.get("LTW_DATA")
    path = Path(root or ".") / "assistant/usage.jsonl"
    if not root or not path.is_file():
        raise Skip(f"assistant usage log usage.jsonl not found under LTW_DATA={root}")
    prices = conn.execute(
        "select model, min_prompt_tokens, valid, input_per_mtok, output_per_mtok,"
        " cache_read_per_mtok, cache_write_per_mtok from ref.model_prices(false)"
        " where provider = 'anthropic'"
    ).fetchall()
    out, logged = [], {}
    ids = Counter()
    for text in path.read_text().splitlines():
        if not text.strip():
            continue
        line = json.loads(text)
        usage = line["usage"]
        fresh = usage.get("input_tokens") or 0
        read = usage.get("cache_read_input_tokens") or 0
        write = usage.get("cache_creation_input_tokens") or 0
        made = usage.get("output_tokens") or 0
        ids[line["response_id"]] += 1
        key = {"trace_id": line["trace_id"], "response_id": line["response_id"]}
        if ids[line["response_id"]] == 2:
            out.append({"rule_id": "duplicate_response_id", **key})
        if ((usage.get("cache_creation") or {}).get("ephemeral_1h_input_tokens") or 0) > 0:
            out.append({"rule_id": "cache_1h_write", **key})
        cost = priced(prices, line, fresh, read, write, made)
        if cost is None:
            out.append({"rule_id": "log_call_unpriced", **key})
            cost = Decimal(0)
        total = logged.setdefault(line["trace_id"], [0, 0, 0, 0, 0, Decimal(0)])
        for k, value in enumerate((1, fresh + read + write, made, read, write, cost)):
            total[k] += value
    mart = {
        bytes(r[0]).hex(): list(r[1:])
        for r in conn.execute(
            "select trace_id, n_calls, input_tokens, output_tokens, cache_read_tokens,"
            " cache_write_tokens, cost_usd from mart.trace where source = 'assistant'"
        ).fetchall()
    }
    log_cost = mart_cost = Decimal(0)
    for trace_id in sorted(logged.keys() & mart.keys()):
        log, row = logged[trace_id], mart[trace_id]
        log_cost, mart_cost = log_cost + log[5], mart_cost + row[5]
        if log[0] != row[0]:
            out.append(
                {"rule_id": "calls_differ", "trace_id": trace_id, "log": log[0], "mart": row[0]}
            )
        if log[1:5] != row[1:5]:
            out.append(
                {
                    "rule_id": "tokens_differ",
                    "trace_id": trace_id,
                    "log": log[1:5],
                    "mart": row[1:5],
                }
            )
    out += [
        {"rule_id": "log_trace_missing_in_mart", "trace_id": t}
        for t in sorted(logged.keys() - mart.keys())
    ]
    out += [
        {"rule_id": "mart_trace_missing_in_log", "trace_id": t}
        for t in sorted(mart.keys() - logged.keys())
        if mart[t][0] > 0
    ]
    off = abs(mart_cost - log_cost) > TOLERANCE * log_cost
    if off:
        out.append(
            {
                "rule_id": "cost_off_over_2pct",
                "log_cost": str(log_cost),
                "mart_cost": str(mart_cost),
            }
        )
    return out


def priced(prices, line, fresh, read, write, made):
    started = datetime.fromisoformat(line["started_at"])
    prompt = fresh + read + write
    fits = [
        p
        for p in prices
        if p[0] == line["model"]
        and p[1] <= prompt
        and p[2].lower <= started
        and (p[2].upper is None or started < p[2].upper)
    ]
    if not fits:
        return None
    _, _, _, rate_in, rate_out, rate_read, rate_write = max(fits, key=lambda p: p[1])
    terms = [(fresh, rate_in), (read, rate_read), (write, rate_write), (made, rate_out)]
    if any(tokens and rate is None for tokens, rate in terms):
        return None
    return sum((tokens * rate for tokens, rate in terms if tokens), Decimal(0)) / MTOK
