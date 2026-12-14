import os
import sys

import pika
from pika.exceptions import AMQPError

STREAMS = {"otlp_spans": ("7D", 20_000_000_000)}


def declare(url: str) -> None:
    conn = pika.BlockingConnection(pika.URLParameters(url))
    try:
        ch = conn.channel()
        for name, (max_age, max_bytes) in STREAMS.items():
            ch.queue_declare(
                name,
                durable=True,
                arguments={
                    "x-queue-type": "stream",
                    "x-max-age": max_age,
                    "x-max-length-bytes": max_bytes,
                },
            )
            print(f"declared {name} max-age {max_age} max-bytes {max_bytes}")
    finally:
        conn.close()


def main() -> int:
    try:
        declare(os.environ["LTW_AMQP_URL"])
    except AMQPError as e:
        print(f"declare failed: {e!r}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
