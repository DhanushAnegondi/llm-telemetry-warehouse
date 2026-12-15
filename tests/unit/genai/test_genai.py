import json
import logging
from concurrent.futures import ThreadPoolExecutor

import pytest
from opentelemetry.sdk.trace.export import SpanExportResult
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import SpanKind

import genai

AT_NS = 1_765_000_000_000_000_000


def live():
    exporter = InMemorySpanExporter()
    return genai.setup("assistant", exporter), exporter


def agent_with_tool(producer, propagate):
    def tool():
        with genai.span(producer, "execute_tool lookup", SpanKind.INTERNAL):
            pass

    with ThreadPoolExecutor(max_workers=1) as pool:
        with genai.span(producer, "invoke_agent ltw-assistant", SpanKind.INTERNAL):
            genai.submit_in_context(pool, tool, propagate=propagate).result()
    genai.end_of_run(producer, AT_NS, 1)


def by_name(exporter):
    return {s.name: s for s in exporter.get_finished_spans()}


def test_tool_span_on_pool_worker_is_child_of_agent_span():
    producer, exporter = live()

    agent_with_tool(producer, propagate=True)

    spans = by_name(exporter)
    root, tool = spans["invoke_agent ltw-assistant"], spans["execute_tool lookup"]
    assert tool.parent.span_id == root.context.span_id
    assert tool.context.trace_id == root.context.trace_id


def test_broken_propagation_drill_orphans_the_tool_span():
    producer, exporter = live()

    agent_with_tool(producer, propagate=False)

    spans = by_name(exporter)
    root, tool = spans["invoke_agent ltw-assistant"], spans["execute_tool lookup"]
    assert tool.parent is None
    assert tool.context.trace_id != root.context.trace_id


def test_content_attributes_are_json_strings():
    producer, exporter = live()
    inputs = [{"role": "user", "parts": [{"type": "text", "content": "mail a@b.io"}]}]
    outputs = [{"role": "assistant", "parts": [{"type": "text", "content": "ok"}]}]
    system = [{"type": "text", "content": "be brief"}]

    with genai.chat_span(producer, "claude-haiku-5-5", "anthropic") as s:
        genai.record_content(s, inputs, outputs, system)
    genai.end_of_run(producer, AT_NS, 1)

    attrs = by_name(exporter)["chat claude-haiku-5-5"].attributes
    assert attrs["gen_ai.input.messages"] == (
        '[{"role":"user","parts":[{"type":"text","content":"mail a@b.io"}]}]'
    )
    assert attrs["gen_ai.output.messages"] == (
        '[{"role":"assistant","parts":[{"type":"text","content":"ok"}]}]'
    )
    assert json.loads(attrs["gen_ai.system_instructions"]) == system


def test_provider_usage_counts_cache_tokens_in_input():
    producer, exporter = live()

    with genai.chat_span(producer, "claude-haiku-5-5", "anthropic") as s:
        genai.record_usage(
            s, uncached_input_tokens=100, output_tokens=7, cache_read=20, cache_write=5
        )
    genai.end_of_run(producer, AT_NS, 1)

    attrs = dict(by_name(exporter)["chat claude-haiku-5-5"].attributes)
    assert {k: v for k, v in attrs.items() if "usage" in k} == {
        "gen_ai.usage.input_tokens": 125,
        "gen_ai.usage.output_tokens": 7,
        "gen_ai.usage.cache_read.input_tokens": 20,
        "gen_ai.usage.cache_write.input_tokens": 5,
        "app.usage_source": "provider",
    }


class FailingExporter(InMemorySpanExporter):
    """Records every span it was asked to export, and fails the export."""

    def export(self, spans):
        super().export(spans)
        return SpanExportResult.FAILURE


def test_export_failures_are_counted_per_span():
    producer = genai.setup("assistant", FailingExporter())

    with genai.chat_span(producer, "claude-haiku-5-5", "anthropic"):
        pass
    stats = genai.end_of_run(producer, AT_NS, 1)

    assert stats == genai.SendStats(sent=1, spans_dropped=0, export_failures=1)


def test_sdk_queue_drops_are_counted():
    producer, _ = live()

    # message text of BatchProcessor.emit, SDK 1.46.1 (docs/sources/otel-python.md py-4)
    logging.getLogger("opentelemetry.sdk._shared_internal").warning(
        "Queue full, dropping %s.", "span"
    )
    stats = genai.end_of_run(producer, AT_NS, 0)

    assert stats.spans_dropped == 1


def test_end_of_run_shuts_the_provider_down():
    producer, exporter = live()
    stopped = []
    exporter.shutdown = lambda: stopped.append(True)

    genai.end_of_run(producer, AT_NS, 0)

    assert stopped == [True]
    assert producer.drops not in logging.getLogger("opentelemetry.sdk").handlers


def test_failed_run_does_not_emit_the_end_of_run_marker():
    producer = genai.setup("assistant", exporter := FailingExporter())

    with genai.chat_span(producer, "claude-haiku-5-5", "anthropic"):
        pass
    genai.end_of_run(producer, AT_NS, 1)

    assert [s.name for s in exporter.get_finished_spans()] == ["chat claude-haiku-5-5"]


def test_run_with_drops_does_not_emit_the_end_of_run_marker():
    producer, exporter = live()
    logging.getLogger("opentelemetry.sdk._shared_internal").warning("Queue full, dropping span.")

    genai.end_of_run(producer, AT_NS, 0)

    assert exporter.get_finished_spans() == ()


def test_traffic_cli_shuts_down_when_replay_finds_no_turns(monkeypatch):
    import traffic.__main__ as cli

    exporter = InMemorySpanExporter()
    stopped = []
    exporter.shutdown = lambda: stopped.append(True)
    monkeypatch.setattr(cli, "OTLPSpanExporter", lambda: exporter)
    monkeypatch.setattr(cli, "turns", lambda month, root: iter([]))

    with pytest.raises(ValueError):
        cli.main(["--month", "2024-02", "--root", "x", "--run", "r"])

    assert stopped == [True]


def test_content_is_utf8_json_with_lone_surrogates_replaced_and_counted():
    producer, exporter = live()
    inputs = [{"role": "user", "parts": [{"type": "text", "content": "é \ud83d 555"}]}]
    outputs = [{"role": "assistant", "parts": [{"type": "text", "content": "\udcf1\ud83d"}]}]

    with genai.chat_span(producer, "gpt-4", "openai") as s:
        genai.record_content(s, inputs, outputs)
    genai.end_of_run(producer, AT_NS, 1)

    attrs = by_name(exporter)["chat gpt-4"].attributes
    assert attrs["gen_ai.input.messages"] == (
        '[{"role":"user","parts":[{"type":"text","content":"é � 555"}]}]'
    )
    assert attrs["gen_ai.output.messages"].endswith('"content":"��"}]}]')
    assert attrs["app.content.surrogates_replaced"] == 3


def test_export_batches_hold_at_most_128_spans():
    sizes = []

    class Batches(InMemorySpanExporter):
        def export(self, spans):
            sizes.append(len(spans))
            return super().export(spans)

    producer = genai.setup("traffic", Batches())
    for _ in range(300):
        with genai.span(producer, "chat_turn", SpanKind.SERVER, AT_NS):
            pass
    genai.end_of_run(producer, AT_NS, 300)

    assert sum(sizes) == 301
    assert max(sizes) == 128


def test_exports_are_split_so_content_bytes_stay_at_most_8_mib():
    exports = []

    class Sizes(InMemorySpanExporter):
        def export(self, spans):
            content = [len(s.attributes.get("gen_ai.input.messages", "")) for s in spans]
            exports.append((len(spans), sum(content)))
            return super().export(spans)

    producer = genai.setup("traffic", Sizes())
    for size in [2**20] * 20 + [9 * 2**20]:
        with genai.span(producer, "chat", SpanKind.CLIENT, AT_NS) as s:
            s.set_attribute("gen_ai.input.messages", "x" * size)
    genai.end_of_run(producer, AT_NS, 21)

    mib = 2**20
    assert exports == [(8, 8 * mib), (8, 8 * mib), (4, 4 * mib), (1, 9 * mib), (1, 0)]
