import argparse
import json
import time
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pandas as pd
from pyspark.sql import Observation, SparkSession
from pyspark.sql import functions as F

from telemetry.cost import Price
from telemetry.trace import COLUMNS, EPOCH, SpanRow, build, utc

OUT_SCHEMA = (
    "trace_id binary, span_id binary, source string, day date, hour timestamp,"
    " call_start timestamp, trace_start timestamp, provider string, request_model string,"
    " response_model string, trace_model string, feature string, tenant string,"
    " prompt_version string, turn_index int, language string, input_tokens bigint,"
    " output_tokens bigint, cache_read_tokens bigint, cache_write_tokens bigint,"
    " price_id bigint, cost_usd decimal(38,12), usage_source string"
)
OUT_NAMES = [c.split()[0] for c in OUT_SCHEMA.split(", ")]
INTS = {
    "stream_offset",
    "file_id",
    "start_ns",
    "end_ns",
    "status_code",
    "input_tokens",
    "output_tokens",
    "cache_read_tokens",
    "cache_write_tokens",
    "turn_index",
}
BOOLS = {"toxic", "redacted", "payload_kept"}


def to_ns(text: str) -> int:
    return (datetime.fromisoformat(text) - EPOCH) // timedelta(microseconds=1) * 1000


def to_price(d: dict) -> Price:
    def rate(key: str) -> Decimal | None:
        return None if d[key] is None else Decimal(d[key])

    return Price(
        d["price_id"],
        d["provider"],
        d["model"],
        d["min_prompt_tokens"],
        to_ns(d["valid_from"]),
        None if d["valid_to"] is None else to_ns(d["valid_to"]),
        rate("input_per_mtok"),
        rate("output_per_mtok"),
        rate("cache_read_per_mtok"),
        rate("cache_write_per_mtok"),
    )


def _py(name: str, value):
    if value is None or value != value:
        return None
    if name in INTS:
        return int(value)
    return bool(value) if name in BOOLS else value


def make_calls(prices: list[Price], day: date):
    def calls(pdf: pd.DataFrame) -> pd.DataFrame:
        spans = [SpanRow(**{k: _py(k, v) for k, v in r.items()}) for r in pdf.to_dict("records")]
        result = build(spans, prices)
        trace = result.row
        start = trace["start_at"]
        if start.date() != day:
            return pd.DataFrame(columns=OUT_NAMES)
        first: dict[bytes, SpanRow] = {}
        for s in sorted(spans, key=lambda s: (s.stream_offset, s.file_id)):
            first.setdefault(s.span_id, s)
        rows = [
            dict(
                trace_id=trace["trace_id"],
                span_id=c.span_id,
                source=trace["source"],
                day=day,
                hour=start.replace(minute=0, second=0, microsecond=0),
                call_start=utc(c.start_ns),
                trace_start=start,
                provider=c.provider,
                request_model=first[c.span_id].request_model,
                response_model=first[c.span_id].response_model,
                trace_model=trace["model"],
                feature=trace["feature"],
                tenant=trace["tenant"],
                prompt_version=trace["prompt_version"],
                turn_index=trace["turn_index"],
                language=trace["language"],
                input_tokens=c.usage.input,
                output_tokens=c.usage.output,
                cache_read_tokens=c.usage.cache_read,
                cache_write_tokens=c.usage.cache_write,
                price_id=c.price_id,
                cost_usd=c.cost,
                usage_source=first[c.span_id].usage_source or "none",
            )
            for c in result.calls
        ]
        return pd.DataFrame(rows, columns=OUT_NAMES)

    return calls


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--inputs", required=True)
    inputs = Path(ap.parse_args().inputs).resolve()
    doc = json.loads(inputs.read_text())
    lake, day = inputs.parents[3], date.fromisoformat(doc["day"])
    started = time.monotonic()
    spark = (
        SparkSession.builder.appName("ltw-daily")
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.sql.ansi.enabled", "true")
        .config("spark.sql.shuffle.partitions", "4")
        .getOrCreate()
    )
    print(
        "spark",
        spark.version,
        "tz",
        spark.conf.get("spark.sql.session.timeZone"),
        "ansi",
        spark.conf.get("spark.sql.ansi.enabled"),
        "files",
        len(doc["files"]),
    )
    paths = [str(lake / f["path"]) for f in doc["files"]]
    files = spark.createDataFrame(
        [(p, f["file_id"]) for p, f in zip(paths, doc["files"], strict=True)],
        "path string, file_id long",
    )
    seen = Observation("spans")
    spans = (
        spark.read.parquet(*paths)
        .select(*COLUMNS, F.regexp_replace("_metadata.file_path", "^file:(//)?", "").alias("path"))
        .join(F.broadcast(files), "path")
        .drop("path")
        .observe(seen, F.count(F.lit(1)).alias("n"))
    )
    prices = [to_price(p) for p in doc["prices"]]
    gold = spans.groupBy("trace_id").applyInPandas(make_calls(prices, day), OUT_SCHEMA)
    out = lake / "gold" / "llm_calls" / f"source={doc['source']}" / f"day={day}"
    out /= f"run-{doc['max_file_id']}-{doc['price_hash']}"
    gold.write.mode("overwrite").parquet(str(out))
    listed, read = sum(f["rows"] for f in doc["files"]), seen.get["n"]
    if read != listed:
        (out / "_SUCCESS").unlink()
        raise SystemExit(f"read {read} span rows, the files list has {listed}")
    n, traces = spark.read.parquet(str(out)).agg(F.count("*"), F.countDistinct("trace_id")).first()
    print(f"gold {out.name} rows={n} traces={traces} seconds={time.monotonic() - started:.1f}")


if __name__ == "__main__":
    main()
