import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

import genai

# The Anthropic SDK writes its own spans to the global provider: test_sdk_own_spans_are_off.
_GLOBAL = InMemorySpanExporter()
_PROVIDER = TracerProvider()
_PROVIDER.add_span_processor(SimpleSpanProcessor(_GLOBAL))
trace.set_tracer_provider(_PROVIDER)


class FlushedSpans:
    """genai producer on an in-memory exporter; reads flush the batch processor first."""

    def __init__(self) -> None:
        self.exporter = InMemorySpanExporter()
        self.producer = genai.setup("assistant", self.exporter)

    def get_finished_spans(self):
        self.producer.provider.force_flush()
        return self.exporter.get_finished_spans()


@pytest.fixture
def spans():
    return FlushedSpans()


@pytest.fixture
def global_spans():
    _GLOBAL.clear()
    return _GLOBAL
