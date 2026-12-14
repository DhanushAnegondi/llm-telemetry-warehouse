import collections
import os
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime, timedelta

from common import make_span, post, read_stream, request, spans_of

SENT = 40
GAP_S = 0.25
RESTART_AT_S = 2.0
RECOVER_DEADLINE_S = 180
COLLECTOR_IMAGE = "otel/opentelemetry-collector-contrib:0.167.0"


def send(n):
    ids, statuses = [], collections.Counter()
    for _ in range(n):
        tid = os.urandom(16)
        status = post(request([make_span(tid, os.urandom(8), "chat", {})]), timeout=15)
        statuses[status] += 1
        if status == 200:
            ids.append(tid)
        time.sleep(GAP_S)
    return ids, statuses


def seen(since):
    counts = collections.Counter()
    for _, body in read_stream(since=since):
        for s in spans_of(body):
            counts[s.trace_id] += 1
    return counts


def components():
    out = subprocess.run(
        ["docker", "run", "--rm", COLLECTOR_IMAGE, "components"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.splitlines()
    for i, line in enumerate(out):
        if line.strip() in ("- name: batch", "- name: queue_batch"):
            print("components:", " | ".join(x.strip() for x in out[i : i + 4]))
    return out


def main() -> int:
    components()
    t0 = datetime.now(UTC) - timedelta(seconds=2)
    before = len(read_stream())
    ids, statuses = send(5)
    time.sleep(2)
    after = len(read_stream())
    print(f"A steady state: messages {before} -> {after}, spans accepted {len(ids)}")
    print("A messages grew", after > before)

    t1 = datetime.now(UTC) - timedelta(seconds=2)
    restart = threading.Timer(
        RESTART_AT_S, lambda: subprocess.run(["docker", "restart", "ltw-rabbitmq"], check=False)
    )
    restart.start()
    started = time.monotonic()
    ids, statuses = send(SENT)
    print(f"B sending took {time.monotonic() - started:.1f}s; http statuses {dict(statuses)}")
    restart.join()
    subprocess.run(["docker", "compose", "up", "-d", "--wait", "rabbitmq"], check=False)
    deadline = time.monotonic() + RECOVER_DEADLINE_S
    counts = seen(t1)
    while time.monotonic() < deadline and not all(i in counts for i in ids):
        counts = seen(t1)
    got = {i: counts.get(i, 0) for i in ids}
    lost = [i for i, c in got.items() if c == 0]
    dup = [i for i, c in got.items() if c > 1]
    print(f"B accepted {len(ids)} received_once {sum(c == 1 for c in got.values())}")
    print(f"B lost {len(lost)} duplicated {len(dup)}")
    print(f"B waited {time.monotonic() - started:.1f}s from first send")
    log = subprocess.run(
        ["docker", "logs", "--since", t0.strftime("%Y-%m-%dT%H:%M:%SZ"), "ltw-collector"],
        capture_output=True,
        text=True,
        check=False,
    )
    lines = [x for x in (log.stdout + log.stderr).splitlines() if "rabbit" in x.lower()]
    print("collector log lines mentioning rabbit:", len(lines))
    for line in lines[:8]:
        print(" ", line[:260])
    return 0 if after > before and not lost else 1


if __name__ == "__main__":
    sys.exit(main())
