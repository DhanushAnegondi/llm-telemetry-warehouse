import subprocess
import sys
from pathlib import Path

L = "tests/integration/test_lander.py::"
O = "tests/unit/telemetry/test_otlp.py::"
MUTANTS = [
    ("M1 parent length check dropped", "src/telemetry/otlp.py",
     "                    or len(s.parent_span_id) not in (0, 8)\n", "",
     [O + "test_a_parent_span_id_of_the_wrong_length_is_an_invalid_span_and_its_sibling_lands"]),
    ("M2 lander skips on ValueError again", "src/telemetry/lander.py",
     "except DecodeError as e:", "except (DecodeError, ValueError) as e:",
     [L + "test_a_value_error_out_of_decode_stops_the_lander_and_dead_letters_nothing"]),
    ("M3 depth cap 1000", "src/telemetry/otlp.py", "MAX_DEPTH = 100\n", "MAX_DEPTH = 1000\n",
     [O + "test_content_nested_deeper_than_100_lands_as_the_raw_string"]),
    ("M4 RecursionError not caught", "src/telemetry/otlp.py",
     "except (ValueError, RecursionError):", "except ValueError:",
     [O + "test_content_nested_deeper_than_100_lands_as_the_raw_string"]),
    ("M5 tool args via json.dumps", "src/assistant/agent.py",
     "args, replaced = genai.content_json(block.input)", "args, replaced = json.dumps(block.input), 0",
     ["tests/unit/assistant/test_assistant_agent.py::"
      "test_tool_arguments_and_result_are_utf8_json_with_lone_surrogates_replaced"]),
    ("M6 byte cap 1 GiB", "src/genai/__init__.py", "MAX_EXPORT_BYTES = 8 * 2**20", "MAX_EXPORT_BYTES = 2**30",
     ["tests/unit/genai/test_genai.py::test_exports_are_split_so_content_bytes_stay_at_most_8_mib"]),
    ("M7 prompt_version not ignored", "collector/config.yaml", "      - app.prompt_version\n", "",
     ["tests/integration/test_collector_redaction.py"]),
    ("M8 Zs translated to Python \\s", "src/telemetry/pii.py",
     'r"\\p{Zs}": " \\u00a0\\u1680\\u2000-\\u200a\\u202f\\u205f\\u3000"', 'r"\\p{Zs}": r"\\s"',
     ["tests/unit/telemetry/test_pii.py", "tests/integration/test_collector_redaction.py"]),
    ("M9 skip writes no ledger row", "src/telemetry/lander.py",
     "        if not ledger.insert_commit(conn, CONSUMER, STREAM, offset, offset, counts=SKIPPED):\n"
     "            return False\n", "",
     [L + "test_a_crash_after_the_skip_commit_resumes_after_the_skipped_offset"]),
    ("M10 print on skip back", "src/telemetry/lander.py",
     "        sink.alert(conn, page)\n    return True\n",
     '        sink.alert(conn, page)\n    print(f"lander: page: {message}", file=sys.stderr)\n    return True\n',
     [L + "test_undecodable_message_commits_the_buffer_then_is_dead_lettered_with_a_page"]),
]
base = subprocess.run(["timeout", "120", "uv", "run", "pytest", "-q", "-p", "no:cacheprovider",
                       *sorted({t for m in MUTANTS for t in m[4]})], capture_output=True, text=True)
print("baseline exit", base.returncode, base.stdout.strip().splitlines()[-1])
for name, path, old, new, tests in MUTANTS:
    f = Path(path)
    orig = f.read_text()
    assert orig.count(old) >= 1, name
    f.write_text(orig.replace(old, new))
    try:
        r = subprocess.run(["timeout", "60", "uv", "run", "pytest", "-q", "-x", "-p", "no:cacheprovider", *tests],
                           capture_output=True, text=True)
    finally:
        f.write_text(orig)
    verdict = "killed" if r.returncode == 1 else f"NOT killed (exit {r.returncode})"
    print(f"{name}: {verdict}; {r.stdout.strip().splitlines()[-1]}")
