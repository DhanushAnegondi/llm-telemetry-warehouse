import contextvars
import hashlib
import json
import logging
import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter, SpanExportResult
from opentelemetry.sdk.trace.id_generator import IdGenerator, RandomIdGenerator
from opentelemetry.trace import Span, SpanKind, Tracer

SCOPE = "ltw.genai"
SCHEMA_URL = "https://opentelemetry.io/schemas/semconv-genai-dev/0.1.0-dev"
MAX_QUEUE_SPANS = 8192
MAX_EXPORT_SPANS = 128
MAX_EXPORT_BYTES = 8 * 2**20
FLUSH_TIMEOUT_MS = 30_000
SDK_LOGGER = "opentelemetry.sdk"
DROP_MESSAGE = "Queue full, dropping"
SURROGATE = re.compile("[\ud800-\udfff]")

# Derived ids: the key names the source record (a turn), the stem is the span name's first word.
_ID_KEY: contextvars.ContextVar[str] = contextvars.ContextVar("ltw_id_key")
_ID_STEM: contextvars.ContextVar[str] = contextvars.ContextVar("ltw_id_stem")


@dataclass(frozen=True, slots=True)
class SendStats:
    sent: int
    spans_dropped: int
    export_failures: int


class _DerivedIds(IdGenerator):
    def __init__(self, source: str) -> None:
        self._source = source

    def _trace(self) -> bytes:
        return hashlib.sha256(f"{self._source}:{_ID_KEY.get()}".encode()).digest()[:16]

    def generate_trace_id(self) -> int:
        return int.from_bytes(self._trace(), "big")

    def generate_span_id(self) -> int:
        digest = hashlib.sha256(self._trace() + _ID_STEM.get().encode()).digest()
        return int.from_bytes(digest[:8], "big")


def _chunks(spans: Sequence[ReadableSpan]) -> Iterator[list[ReadableSpan]]:
    chunk, size = [], 0
    for s in spans:
        n = sum(
            len(v.encode(errors="surrogatepass"))
            for v in s.attributes.values()
            if isinstance(v, str)
        )
        if chunk and size + n > MAX_EXPORT_BYTES:
            yield chunk
            chunk, size = [], 0
        chunk.append(s)
        size += n
    if chunk:
        yield chunk


class _CountingExporter(SpanExporter):
    def __init__(self, inner: SpanExporter) -> None:
        self._inner = inner
        self.failed = 0

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        result, done = SpanExportResult.SUCCESS, 0
        try:
            for chunk in _chunks(spans):
                if self._inner.export(chunk) is not SpanExportResult.SUCCESS:
                    self.failed += len(chunk)
                    result = SpanExportResult.FAILURE
                done += len(chunk)
        except Exception:
            self.failed += len(spans) - done
            raise
        return result

    def shutdown(self) -> None:
        self._inner.shutdown()


class _DropCounter(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.WARNING)
        self.dropped = 0

    def emit(self, record: logging.LogRecord) -> None:
        if record.getMessage().startswith(DROP_MESSAGE):
            self.dropped += 1


@dataclass(frozen=True, slots=True)
class Producer:
    provider: TracerProvider
    tracer: Tracer
    exporter: _CountingExporter
    drops: _DropCounter


def setup(
    service: str,
    exporter: SpanExporter,
    *,
    id_source: str | None = None,
    replay_run: str | None = None,
) -> Producer:
    attributes = {"service.name": service}
    if replay_run:
        attributes["app.replay_run"] = replay_run
    ids = _DerivedIds(id_source) if id_source else RandomIdGenerator()
    provider = TracerProvider(resource=Resource.create(attributes), id_generator=ids)
    counted = _CountingExporter(exporter)
    provider.add_span_processor(
        BatchSpanProcessor(
            counted, max_queue_size=MAX_QUEUE_SPANS, max_export_batch_size=MAX_EXPORT_SPANS
        )
    )
    drops = _DropCounter()
    logging.getLogger(SDK_LOGGER).addHandler(drops)
    return Producer(provider, provider.get_tracer(SCOPE, schema_url=SCHEMA_URL), counted, drops)


@contextmanager
def span(
    producer: Producer,
    name: str,
    kind: SpanKind,
    start_ns: int | None = None,
    *,
    attributes: Mapping[str, object] | None = None,
    id_key: str | None = None,
) -> Iterator[Span]:
    """Current span from start_ns; it ends at start_ns too (zero duration), or now when None."""
    key = _ID_KEY.set(id_key) if id_key is not None else None
    stem = _ID_STEM.set(name.split(" ")[0])
    try:
        current = producer.tracer.start_span(
            name, kind=kind, start_time=start_ns, attributes=attributes
        )
    finally:
        _ID_STEM.reset(stem)
    try:
        with trace.use_span(current):
            yield current
    finally:
        current.end(end_time=start_ns)
        if key is not None:
            _ID_KEY.reset(key)


@contextmanager
def chat_span(
    producer: Producer, model: str, provider: str, start_ns: int | None = None
) -> Iterator[Span]:
    attributes = {
        "gen_ai.operation.name": "chat",
        "gen_ai.provider.name": provider,
        "gen_ai.request.model": model,
    }
    with span(producer, f"chat {model}", SpanKind.CLIENT, start_ns, attributes=attributes) as s:
        yield s


def record_usage(
    span: Span,
    input_tokens: int,
    output_tokens: int,
    cache_read: int | None = None,
    cache_write: int | None = None,
    source: str = "provider",
) -> None:
    """input_tokens excludes cache tokens (Anthropic); the span total includes them (D-006)."""
    span.set_attribute(
        "gen_ai.usage.input_tokens", input_tokens + (cache_read or 0) + (cache_write or 0)
    )
    span.set_attribute("gen_ai.usage.output_tokens", output_tokens)
    if cache_read is not None:
        span.set_attribute("gen_ai.usage.cache_read.input_tokens", cache_read)
    if cache_write is not None:
        span.set_attribute("gen_ai.usage.cache_write.input_tokens", cache_write)
    span.set_attribute("app.usage_source", source)


def content_json(value: object) -> tuple[str, int]:
    return SURROGATE.subn("\ufffd", json.dumps(value, ensure_ascii=False, separators=(",", ":")))


def record_content(
    span: Span, inputs: list[dict], outputs: list[dict], system: list[dict] | None = None
) -> None:
    """JSON strings, not structured values: the Collector redaction masks strings only (D-015)."""
    replaced = 0
    for key, value in (
        ("gen_ai.input.messages", inputs),
        ("gen_ai.output.messages", outputs),
        ("gen_ai.system_instructions", system),
    ):
        if value is not None:
            text, n = content_json(value)
            span.set_attribute(key, text)
            replaced += n
    if replaced:
        span.set_attribute("app.content.surrogates_replaced", replaced)


def submit_in_context(
    pool: ThreadPoolExecutor, fn: Callable, *args: object, propagate: bool = True
) -> Future:
    """ThreadPoolExecutor.submit does not copy context vars; propagate=False is the drill."""
    if not propagate:
        return pool.submit(fn, *args)
    return pool.submit(contextvars.copy_context().run, fn, *args)


def shutdown(producer: Producer) -> None:
    logging.getLogger(SDK_LOGGER).removeHandler(producer.drops)
    producer.provider.shutdown()


def end_of_run(producer: Producer, at_ns: int, sent: int) -> SendStats:
    """Flush, send the ltw.end_of_run marker at the producer's clock, shut down.

    A run that lost spans sends no marker: the modeler would read the month as complete.
    """
    producer.provider.force_flush(FLUSH_TIMEOUT_MS)
    if not (producer.exporter.failed or producer.drops.dropped):
        id_key = f"end_of_run:{at_ns}"
        with span(producer, "ltw.end_of_run", SpanKind.INTERNAL, at_ns, id_key=id_key):
            pass
        producer.provider.force_flush(FLUSH_TIMEOUT_MS)
    shutdown(producer)
    return SendStats(sent, producer.drops.dropped, producer.exporter.failed)
