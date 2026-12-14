import contextlib
import os
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

import pika

ROOT = Path(__file__).resolve().parents[2]
IMAGE = "otel/opentelemetry-collector-contrib:0.167.0"
NETWORK = "ltw_default"
AMQP = os.environ.get("LTW_AMQP_URL") or "amqp://{}:{}@127.0.0.1:55672/%2F".format(
    os.environ.get("RABBITMQ_DEFAULT_USER") or "ltw",
    os.environ.get("RABBITMQ_DEFAULT_PASS") or "ltw_dev_rabbit",
)


def stream_name(tag: str) -> str:
    return f"otlp_spans_{tag}_{os.getpid()}"


@contextlib.contextmanager
def scratch_stream(name: str):
    conn = pika.BlockingConnection(pika.URLParameters(AMQP))
    try:
        ch = conn.channel()
        ch.queue_declare(
            name,
            durable=True,
            arguments={"x-queue-type": "stream", "x-max-age": "1D", "x-max-length-bytes": 10**9},
        )
        try:
            yield name
        finally:
            ch.queue_delete(name)
    finally:
        conn.close()


@contextlib.contextmanager
def scratch_collector(stream: str, ready_s: int = 40):
    name = f"drill-collector-{os.getpid()}"
    cfg = (ROOT / "collector/config.yaml").read_text()
    assert "routing_key: otlp_spans" in cfg
    cfg = cfg.replace("routing_key: otlp_spans", f"routing_key: {stream}")
    user = os.environ.get("RABBITMQ_DEFAULT_USER") or "ltw"
    pw = os.environ.get("RABBITMQ_DEFAULT_PASS") or "ltw_dev_rabbit"
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "config.yaml"
        path.write_text(cfg)
        path.chmod(0o644)
        run = ["docker", "run", "-d", "--name", name, "--network", NETWORK, "--memory", "512m"]
        run += ["-e", f"RABBITMQ_DEFAULT_USER={user}", "-e", f"RABBITMQ_DEFAULT_PASS={pw}"]
        run += ["-p", "127.0.0.1::4318", "-v", f"{path}:/etc/otelcol-contrib/config.yaml:ro", IMAGE]
        subprocess.run(run, check=True, capture_output=True)
        try:
            port = (
                subprocess.run(
                    ["docker", "port", name, "4318/tcp"], check=True, capture_output=True, text=True
                )
                .stdout.split(":")[-1]
                .strip()
            )
            deadline = time.monotonic() + ready_s
            while time.monotonic() < deadline:
                log = subprocess.run(["docker", "logs", name], capture_output=True, text=True)
                if "Everything is ready" in log.stdout + log.stderr:
                    break
                time.sleep(1)
            else:
                raise RuntimeError(f"{name} not ready in {ready_s} s")
            yield f"http://127.0.0.1:{port}"
        finally:
            subprocess.run(["docker", "rm", "-f", name], capture_output=True)


def collector_up(endpoint: str, body: bytes, timeout: int = 30):
    req = urllib.request.Request(
        endpoint + "/v1/traces", body, {"Content-Type": "application/x-protobuf"}
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status
    except urllib.error.HTTPError as e:
        return e.code
