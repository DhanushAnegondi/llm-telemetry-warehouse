import resource
import sys
import time
from collections import defaultdict
from pathlib import Path

from traffic.usage import rebuild_usage
from traffic.wildchat import turns


def main(month: str, root: Path) -> None:
    began = time.monotonic()
    calls: dict[str, int] = defaultdict(int)
    tokens: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for turn in turns(month, root):
        usage = rebuild_usage(turn.history, turn.reply)
        calls[turn.model] += 1
        tokens[turn.model][0] += usage.input_tokens
        tokens[turn.model][1] += usage.output_tokens
    print(f"month {month} calls {sum(calls.values())}")
    for model in sorted(calls):
        print(f"{model} calls {calls[model]} input {tokens[model][0]} output {tokens[model][1]}")
    rss_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024
    print(f"wall_s {time.monotonic() - began:.0f} peak_rss_mb {rss_mb}")


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]))
