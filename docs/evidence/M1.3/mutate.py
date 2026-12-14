"""Mutation check: each mutant must turn its named test red (exit 1 of its pytest run)."""
# run: uv run python docs/evidence/M1.3/mutate.py

import subprocess
import sys
from pathlib import Path

G, R = Path("src/genai/__init__.py"), Path("src/traffic/replay.py")
TG, TR = "tests/unit/genai/test_genai.py", "tests/unit/traffic/test_replay.py"
M, A = Path("src/traffic/__main__.py"), Path("src/assistant/agent.py")
TA = "tests/unit/assistant/test_assistant_agent.py"
MUTANTS = [
    (G, "self._trace() + _ID_STEM.get().encode()", "self._trace()", TR, "span_tree"),
    (G, "_DerivedIds(id_source) if id_source else ", "", TR, "rerun_gives_the_same_ids"),
    (G, "contextvars.copy_context().run, fn", "fn", TG, "child_of_agent_span"),
    (G, "if not propagate:", "if False:", TG, "drill_orphans"),
    (G, '"gen_ai.input.messages", _json(inputs)', '"gen_ai.input.messages", inputs', TG, "json"),
    (G, "current.end(end_time=start_ns)", "current.end()", TR, "span_tree"),
    (G, "(cache_read or 0) + (cache_write or 0)", "0", TG, "cache_tokens_in_input"),
    (G, "if result is not SpanExportResult.SUCCESS:", "if False:", TG, "failures_are_counted"),
    (G, '"Queue full, dropping"', '"Queue full: dropping"', TG, "drops_are_counted"),
    (G, '"ltw.end_of_run", SpanKind.INTERNAL', '"ltw.eor", SpanKind.INTERNAL', TR, "span_tree"),
    (R, "// timedelta(microseconds=1) * 1000", "// timedelta(seconds=1) * 1000", TR, "span_tree"),
    (R, 'turn.country or "unknown"', "turn.country", TR, "null_country"),
    (R, "chat.set_attributes(app)", "pass", TR, "span_tree"),
    (R, 'turn.language or "unknown"', "turn.language", TR, "null_country"),
    (
        M,
        "return 1 if stats.spans_dropped or stats.export_failures else 0",
        "return 0",
        TR,
        "exits_1",
    ),
    (G, "(cache_read or 0) + (cache_write or 0)", "0", TA, "d006"),
    (
        A,
        "genai.submit_in_context(pool, _run_tool, producer, b)",
        "pool.submit(_run_tool, producer, b)",
        TA,
        "tool_loop_tree",
    ),
]


def main() -> int:
    survived = 0
    for path, old, new, test, name in MUTANTS:
        source = path.read_text()
        assert source.count(old) == 1, f"mutant site not unique in {path}: {old}"
        path.write_text(source.replace(old, new))
        try:
            run = subprocess.run(
                ["uv", "run", "pytest", "-q", "-x", test, "-k", name],
                capture_output=True,
                text=True,
            )
        finally:
            path.write_text(source)
        verdict = "KILLED" if run.returncode == 1 else "SURVIVED"
        survived += verdict == "SURVIVED"
        print(f"{verdict} {path.name}: {old!r} -> {new!r} [{name}]")
    print(f"mutants {len(MUTANTS)} survived {survived}")
    return 1 if survived else 0


if __name__ == "__main__":
    sys.exit(main())
