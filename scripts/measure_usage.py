import resource
import sys
import time
from collections import defaultdict
from pathlib import Path

from traffic.usage import rebuild_usage
from traffic.wildchat import turns

KB_PER_MB = 1024


def main(month: str, root: Path) -> None:
    began = time.monotonic()
    totals: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])
    for turn in turns(month, root):
        usage = rebuild_usage(turn.history, turn.reply)
        row = totals[turn.model]
        row[0] += 1
        row[1] += usage.input_tokens
        row[2] += usage.output_tokens
    print(f"month {month} calls {sum(row[0] for row in totals.values())}")
    for model, (calls, tokens_in, tokens_out) in sorted(totals.items()):
        print(f"{model} calls {calls} input {tokens_in} output {tokens_out}")
    # shortcut: ru_maxrss is KiB on Linux only (bytes on macOS), upgrade if run elsewhere
    rss_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // KB_PER_MB
    print(f"wall_s {time.monotonic() - began:.0f} peak_rss_mb {rss_mb}")


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]))
