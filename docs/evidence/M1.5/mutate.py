import os
import shutil
import subprocess
import sys
from pathlib import Path

UNIT = "tests/unit/telemetry/"
IT = "tests/integration/test_lander.py::"
OT, LA, LG, LE, PI = (
    "src/telemetry/otlp.py",
    "src/telemetry/lander.py",
    "src/telemetry/landing.py",
    "src/telemetry/ledger.py",
    "src/telemetry/pii.py",
)
DECODE = UNIT + "test_otlp.py::test_decode_types_columns_drops_a_bad_id_and_counts"
SPLIT = (
    UNIT
    + "test_otlp.py::test_decode_splits_kept_content_masks_the_planted_email_and_counts_non_json"
)
KEEP = UNIT + "test_otlp.py::test_keep_payload_rules_on_the_sample_trace_with_bucket_30"
TWO = UNIT + "test_land.py::test_two_traces_with_one_duplicate_land_as_hand_counted"
ACK = "        stream.ack(pending[-1][0].tag)\n"
COMMIT = "        if not commit(conn, done):\n            return False\n"
MUTANTS = [
    ("all-zero span id kept", OT, "                    or not any(s.span_id)\n", "", DECODE),
    ("rule 6 bucket widened", OT, "or bucket < KEEP_BUCKETS", "or bucket < 31", KEEP),
    ("rule 5 language dropped", OT, 'or span.language not in (None, "English")', "or False", KEEP),
    ("typed column ignores branch", OT, "if branch == want:", "if True:", DECODE),
    (
        "payload not masked",
        OT,
        "masked, hits = _mask(value, pats)",
        "masked, hits = value, 0",
        SPLIT,
    ),
    ("attrs_json unsorted", OT, "sort_keys=True", "sort_keys=False", DECODE),
    (
        "scan counts but keeps text",
        PI,
        "text, n = p.subn(MASK, text)",
        "n = len(p.findall(text))",
        UNIT + "test_pii.py",
    ),
    ("no dedup in a flush", LA, "if (s.trace_id, s.span_id) in kept_at:", "if False:", TWO),
    (
        "payload dedup by key dropped",
        LA,
        "== p.stream_offset and key not in seen",
        "== p.stream_offset",
        UNIT + "test_land.py::test_duplicates_keep_one_payload_set_from_the_landed_occurrence",
    ),
    (
        "payload offset check dropped",
        LA,
        "if kept_at[(p.trace_id, p.span_id)] == p.stream_offset and ",
        "if ",
        UNIT + "test_land.py::test_a_later_kept_copy_of_an_unkept_span_adds_no_payload",
    ),
    (
        "watermark not capped",
        LG,
        "min(r.end_ns, landed_at_ns + WM_SLACK_NS)",
        "r.end_ns",
        UNIT + "test_land.py::test_watermark_caps_end_ns_at_landed_at_plus_300_s",
    ),
    ("eor from any span", LG, "if r.name == END_OF_RUN", "if True", TWO),
    (
        "one offset in file names",
        LG,
        "-{first:015d}-{last:015d}.parquet",
        "-{first:015d}.parquet",
        TWO,
    ),
    (
        "buffer skipped on decode failure",
        LA,
        "if pending and not flush():",
        "if False:",
        IT + "test_undecodable_message_commits_the_buffer_first_then_skip_offset",
    ),
    (
        "skip-offset unchecked",
        LA,
        "if n != expected:",
        "if False:",
        IT + "test_undecodable_message_commits_the_buffer_first_then_skip_offset",
    ),
    (
        "fence removed",
        LE,
        "%(first)s > (select",
        "%(first)s > -1 + 0 * (select",
        IT + "test_a_stale_instance_is_fenced_and_writes_no_ledger_row",
    ),
    (
        "ack before commit",
        LA,
        COMMIT + ACK,
        ACK + COMMIT,
        IT + "test_crash_after_commit_before_ack_does_not_land_twice",
    ),
    (
        "no flush at a full prefetch window",
        LA,
        "                or len(pending) >= PREFETCH\n",
        "",
        IT + "test_a_full_prefetch_window_flushes_instead_of_stalling",
    ),
    (
        "comment line ends the pattern list",
        PI,
        'if item.startswith("#"):',
        "if False:",
        UNIT + "test_pii.py::test_patterns_skip_a_comment_line_between_items",
    ),
]
survived = 0
for cache in Path("src").rglob("__pycache__"):
    shutil.rmtree(cache)
for name, file, old, new, test in MUTANTS:
    path = Path(file)
    src = path.read_text()
    if src.count(old) != 1:
        print(f"ANCHOR {name}: found {src.count(old)} times")
        survived += 1
        continue
    path.write_text(src.replace(old, new))
    try:
        r = subprocess.run(
            ["uv", "run", "pytest", test, "-q", "-x", "-p", "no:cacheprovider"],
            capture_output=True,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
            text=True,
        )
    finally:
        path.write_text(src)
    verdict = "RED" if r.returncode == 1 else f"SURVIVED exit={r.returncode}"
    survived += r.returncode != 1
    print(f"{verdict:8} {name:34} {file} -> {test.split('::')[-1]}")
print(f"mutants {len(MUTANTS)} survived {survived}")
sys.exit(1 if survived else 0)
