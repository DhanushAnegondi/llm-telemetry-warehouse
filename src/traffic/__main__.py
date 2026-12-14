import argparse
import sys
from datetime import date
from pathlib import Path

from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

import genai
from traffic.replay import ID_SOURCE, replay
from traffic.wildchat import NoShards, turns


def _speed(text: str) -> float:
    value = float(text)
    if value <= 0:
        raise argparse.ArgumentTypeError(f"speed must be > 0, got {text}")
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m traffic", description="Replay a WildChat month"
    )
    parser.add_argument("--month", required=True, help="YYYY-MM, e.g. 2024-02")
    parser.add_argument(
        "--root", type=Path, required=True, help="folder that holds wildchat/ (data/raw)"
    )
    parser.add_argument("--run", required=True, help="replay run id, e.g. r-2024-02-a")
    parser.add_argument("--day", type=date.fromisoformat, help="only this UTC day, YYYY-MM-DD")
    parser.add_argument("--speed", type=_speed, default=1000.0, help="x real time")
    args = parser.parse_args(argv)
    # OTLPSpanExporter reads OTEL_EXPORTER_OTLP_ENDPOINT (interfaces 15), default localhost:4318
    producer = genai.setup("traffic", OTLPSpanExporter(), id_source=ID_SOURCE, replay_run=args.run)
    try:
        selected = turns(args.month, args.root)
        if args.day:
            selected = (t for t in selected if t.event_time.date() == args.day)
        stats = replay(selected, args.speed, producer)
    except NoShards as e:
        print(e, file=sys.stderr)
        return 2
    finally:
        genai.shutdown(producer)
    print(
        f"run={args.run} turns_sent={stats.sent} spans_dropped={stats.spans_dropped} "
        f"export_failures={stats.export_failures}"
    )
    return 1 if stats.spans_dropped or stats.export_failures else 0


if __name__ == "__main__":
    sys.exit(main())
