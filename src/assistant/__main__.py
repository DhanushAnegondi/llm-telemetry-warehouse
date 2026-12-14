"""python -m assistant --n 3 --prompt-version assistant-v1 --budget-usd 0.05"""

import argparse
import os
import sys
import time
from pathlib import Path

import anthropic
import pyarrow.parquet as pq
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

import genai
from assistant import agent


def wildchat_prompts(root: Path, n: int) -> list[str]:
    """First user turn of the first n English conversations that are not toxic or redacted.

    Prompts over 600 characters are skipped (not cut) to keep the smoke run cheap.
    """
    if n < 1:
        return []
    out: list[str] = []
    for f in sorted(Path(root).glob("*.parquet")):
        cols = ["conversation", "language", "toxic", "redacted"]
        for batch in pq.ParquetFile(f).iter_batches(batch_size=1000, columns=cols):
            for r in batch.to_pylist():
                text = r["conversation"][0]["content"] if r["conversation"] else ""
                if r["language"] == "English" and not r["toxic"] and not r["redacted"]:
                    if 0 < len(text) <= 600:
                        out.append(text)
                if len(out) == n:
                    return out
    return out


def make_client(**kw) -> anthropic.Anthropic:
    # The SDK retries 408, 409, 429 and 5xx (529 included) with backoff. Its own OpenTelemetry
    # spans are off: they would be a second priced leaf next to genai.chat_span for each call.
    return anthropic.Anthropic(max_retries=4, timeout=30.0, open_telemetry=False, **kw)


def main(argv: list[str] | None = None, client: anthropic.Anthropic | None = None) -> int:
    data = Path(os.environ.get("LTW_DATA", "data"))
    p = argparse.ArgumentParser(prog="assistant")
    p.add_argument("--n", type=int, default=3)
    p.add_argument("--prompt-version", default="assistant-v1")
    p.add_argument("--budget-usd", type=float, default=0.05)
    p.add_argument("--wildchat", type=Path, default=data / "raw" / "wildchat")
    p.add_argument("--no-propagate", action="store_true", help="drill: tool spans lose the parent")
    p.add_argument("--log", type=Path, default=data / "assistant" / "usage.jsonl")
    a = p.parse_args(argv)
    if client is None:
        if not os.environ.get("ANTHROPIC_API_KEY"):
            print("ANTHROPIC_API_KEY is not set in the environment", file=sys.stderr)
            return 2
        client = make_client()
    prompts = wildchat_prompts(a.wildchat, a.n)
    # OTLPSpanExporter reads OTEL_EXPORTER_OTLP_ENDPOINT, default localhost:4318
    producer = genai.setup("assistant", OTLPSpanExporter())
    budget = agent.Budget(a.budget_usd)
    traces = answers = stopped = answer_calls = 0
    budget_stop = "no"
    try:
        for i, prompt in enumerate(prompts, 1):
            traces += 1
            try:
                r = agent.answer(
                    prompt,
                    a.prompt_version,
                    client,
                    a.log,
                    budget=budget,
                    producer=producer,
                    propagate=not a.no_propagate,
                )
            except agent.BudgetExceeded:
                budget_stop = "yes"
                break
            except agent.Stopped as e:
                print(f"prompt {i}/{len(prompts)} stopped: {e}")
                stopped += 1
                continue
            answers += 1
            answer_calls += r.calls
            print(f"prompt {i}/{len(prompts)} calls={r.calls} cost_usd={r.cost_usd:.6f}")
    finally:
        stats = genai.end_of_run(producer, time.time_ns(), traces)
    print(
        f"traces={traces} answers={answers} stopped={stopped} answer_calls={answer_calls} "
        f"budget_stop={budget_stop} spent_usd={budget.spent:.6f} send={stats}"
    )
    return 1 if stats.spans_dropped or stats.export_failures else 0


if __name__ == "__main__":
    sys.exit(main())
