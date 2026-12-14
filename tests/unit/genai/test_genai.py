import json
import logging
from concurrent.futures import ThreadPoolExecutor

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
        genai.record_usage(s, 100, 7, cache_read=20, cache_write=5)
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
    def export(self, spans):
        return SpanExportResult.FAILURE


def test_export_failures_are_counted_per_span():
    producer = genai.setup("assistant", FailingExporter())

    with genai.chat_span(producer, "claude-haiku-5-5", "anthropic"):
        pass
    stats = genai.end_of_run(producer, AT_NS, 1)

    assert stats == genai.SendStats(sent=1, spans_dropped=0, export_failures=2)


def test_sdk_queue_drops_are_counted():
    producer, _ = live()

    # message text of BatchProcessor.emit, SDK 1.46.1 (docs/sources/otel-python.md py-4)
    logging.getLogger("opentelemetry.sdk._shared_internal").warning(
        "Queue full, dropping %s.", "span"
    )
    stats = genai.end_of_run(producer, AT_NS, 0)

    assert stats.spans_dropped == 1
