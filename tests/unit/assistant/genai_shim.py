"""Test-only stand-in for src/genai (M1.3), same signatures as docs/design.md section 15.

Used by conftest.py only when the real `genai` is not importable. D-006 lives in record_usage.
"""

import contextlib
import contextvars
import json

from opentelemetry import trace
from opentelemetry.trace import SpanKind


def chat_span(model, provider, start_ns=None):
    @contextlib.contextmanager
    def cm():
        tracer = trace.get_tracer("ltw.genai")
        with tracer.start_as_current_span(
            f"chat {model}", kind=SpanKind.CLIENT, start_time=start_ns
        ) as span:
            span.set_attribute("gen_ai.operation.name", "chat")
            span.set_attribute("gen_ai.provider.name", provider)
            span.set_attribute("gen_ai.request.model", model)
            yield span

    return cm()


def record_usage(span, input_tokens, output_tokens, cache_read=0, cache_write=0, source="provider"):
    span.set_attribute("gen_ai.usage.input_tokens", input_tokens + cache_read + cache_write)
    span.set_attribute("gen_ai.usage.output_tokens", output_tokens)
    span.set_attribute("gen_ai.usage.cache_read.input_tokens", cache_read)
    span.set_attribute("gen_ai.usage.cache_write.input_tokens", cache_write)
    span.set_attribute("app.usage_source", source)


def record_content(span, inputs, outputs, system=None):
    span.set_attribute("gen_ai.input.messages", json.dumps(inputs, separators=(",", ":")))
    span.set_attribute("gen_ai.output.messages", json.dumps(outputs, separators=(",", ":")))
    if system:
        span.set_attribute("gen_ai.system_instructions", json.dumps(system, separators=(",", ":")))


def submit_in_context(pool, fn, *args):
    return pool.submit(contextvars.copy_context().run, fn, *args)


def setup(service, endpoint, id_source=None):
    raise NotImplementedError("tests install their own in-memory provider")


def end_of_run(provider, at_ns):
    provider.force_flush()
