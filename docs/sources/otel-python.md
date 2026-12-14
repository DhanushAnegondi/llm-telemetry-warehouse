# Source cards: OpenTelemetry Python SDK and OTLP exporter (P1)
Fetched 2026-12-14. Code quotes copied from github.com/open-telemetry/opentelemetry-python at tag v1.46.1 (released 2026-12-04, latest release on 2026-12-14).
Prose quotes from opentelemetry.io docs source (github.com/open-telemetry/opentelemetry.io, branch main, content/en/docs/languages/python/), no doc version number is shown on those pages.
Base: PY = https://github.com/open-telemetry/opentelemetry-python/blob/v1.46.1

## P1 Versions

### py-1 current PyPI versions
claim: opentelemetry-sdk, opentelemetry-exporter-otlp, opentelemetry-exporter-otlp-proto-grpc and opentelemetry-proto are all 1.46.1, uploaded 2026-12-04. opentelemetry-proto 1.46.1 requires Python >=3.10 and protobuf >=5.0,<8.0.
url: https://pypi.org/project/opentelemetry-sdk/
version: 1.46.1
fetched: 2026-12-14
quote: "version 1.46.1 (info.version of https://pypi.org/pypi/opentelemetry-sdk/json; upload_time 2026-12-04T21:26:00)"
note: Quote is the PyPI JSON API field, not prose. Same call returned 1.46.1 for the other three project names (pypi.org/project/opentelemetry-exporter-otlp/, .../opentelemetry-exporter-otlp-proto-grpc/, .../opentelemetry-proto/). Python and protobuf bounds: PY/opentelemetry-proto/pyproject.toml L11 and L29 ("protobuf>=5.0, < 8.0").

## P2 Explicit event time

### py-2 start_span takes start_time, Span.end takes end_time (ns)
claim: Tracer.start_span(name, context=None, kind, attributes, links, start_time=None, record_exception=True) accepts start_time as an int; Span.end(end_time=None) accepts end_time. Both default to time_ns() when None, so values are Unix epoch nanoseconds. start_as_current_span also takes start_time. Create the span, set attributes, then call span.end(end_time=<ns>) to keep replayed event time.
url: https://github.com/open-telemetry/opentelemetry-python/blob/v1.46.1/opentelemetry-sdk/src/opentelemetry/sdk/trace/__init__.py#L1254
version: 1.46.1
fetched: 2026-12-14
quote: "self._end_time = end_time if end_time is not None else time_ns()"
quote2 (L1028): "self._start_time = start_time if start_time is not None else time_ns()"
note: Signature at L1254-L1262; Span.start at L1019; Span.end at L1032; end() on a span that was never started raises RuntimeError (L1034-L1035); a second end() only logs "Calling end() on an ended span." (L1037). Nothing in this file checks end_time >= start_time (the OTLP proto says it is "expected", see otlp-proto.md). BatchSpanProcessor does not rewrite timestamps (export/__init__.py).
note2: A span passed context=<extracted Context> becomes a child of the extracted remote parent (parameter `context` in the same signature).

## P3 BatchSpanProcessor

### py-3 defaults and settings
claim: BatchSpanProcessor(span_exporter, max_queue_size=2048, schedule_delay_millis=5000, max_export_batch_size=512, export_timeout_millis=30000). max_export_batch_size must be <= max_queue_size and max_queue_size > 0. Env vars OTEL_BSP_SCHEDULE_DELAY, OTEL_BSP_EXPORT_TIMEOUT, OTEL_BSP_MAX_QUEUE_SIZE exist in env.py; the env var for max_export_batch_size was not read (unverified, expected OTEL_BSP_MAX_EXPORT_BATCH_SIZE).
url: https://github.com/open-telemetry/opentelemetry-python/blob/v1.46.1/opentelemetry-sdk/src/opentelemetry/sdk/trace/export/__init__.py#L41
version: 1.46.1
fetched: 2026-12-14
quote: "_DEFAULT_SCHEDULE_DELAY_MILLIS = 5000 _DEFAULT_MAX_EXPORT_BATCH_SIZE = 512 _DEFAULT_EXPORT_TIMEOUT_MILLIS = 30000 _DEFAULT_MAX_QUEUE_SIZE = 2048"
note: Validation at export/__init__.py L288-L296: "max_export_batch_size must be less than or equal to max_queue_size."

### py-4 queue full: warn and drop, no blocking
claim: When the in-memory queue already holds max_queue_size spans, emit() logs a warning, counts a drop and still appends the new span; the queue is a collections.deque with maxlen, so the oldest queued item falls off the other end (export pops from the right, new items go in on the left: inference from the two lines below, not stated in prose). No back-pressure on the caller, no retry of dropped spans.
url: https://github.com/open-telemetry/opentelemetry-python/blob/v1.46.1/opentelemetry-sdk/src/opentelemetry/sdk/_shared_internal/__init__.py#L204
version: 1.46.1
fetched: 2026-12-14
quote: "_logger.warning("Queue full, dropping %s.", self._exporting)"
quote2 (L207): "This will drop a log from the right side if the queue is at _max_queue_size."
note: Queue built at L104 `collections.deque([], max_queue_size)`; export takes `self._queue.pop()` at L188 and emit uses `self._queue.appendleft(data)` at L208. The "log" wording in the comment is generic shared code for logs and spans. A replay producer that is faster than the exporter will lose spans silently (warning only); size max_queue_size or throttle the producer.

## P4 Context propagation

### py-5 context lives in a ContextVar
claim: The default Context implementation stores the current context in a contextvars.ContextVar, so it is per thread and per asyncio task. Whether a new thread starts with an empty Context depends on the Python version: since Python 3.14 a Thread may inherit context via its `context` argument or `thread_inherit_context` (enabled by default on free-threaded builds; https://docs.python.org/3/library/threading.html#threading.Thread). Do not rely on either; propagate context per submitted task.
url: https://github.com/open-telemetry/opentelemetry-python/blob/v1.46.1/opentelemetry-api/src/opentelemetry/context/contextvars_context.py
version: 1.46.1
fetched: 2026-12-14
quote: "self._current_context = ContextVar(self._CONTEXT_KEY, default=Context())"

### py-6 ThreadPoolExecutor: official answer is the threading instrumentation
claim: Official guidance is the opentelemetry-instrumentation-threading package (opentelemetry-python-contrib, latest release v0.67b1, beta) which wraps threading.Thread, Timer and ThreadPoolExecutor.submit to attach the submitter's context in the worker. The OTel docs fetched do not state whether plain executor.submit copies context; UNVERIFIED from allowed domains (Python's own docs are not an allowed source here). Without the instrumentor, pass the context explicitly: capture with opentelemetry.context.get_current() and attach()/detach() in the worker, or pass context= to start_span.
url: https://github.com/open-telemetry/opentelemetry-python-contrib/blob/main/instrumentation/opentelemetry-instrumentation-threading/src/opentelemetry/instrumentation/threading/__init__.py#L22
version: contrib release v0.67b1 (GitHub releases API 2026-12-14)
fetched: 2026-12-14
quote: "new threads created using threading.Thread, threading.Timer, or within futures.ThreadPoolExecutor will have the current OpenTelemetry context attached"
note: Quote is from the module docstring. Wrapper code: `futures.ThreadPoolExecutor` submit wrapped at L100-L102 and context.attach(otel_context) at L163. README says: "ensure that the OpenTelemetry context is propagated across threads."

### py-7 inject/extract with the propagator API for a message queue
claim: propagate.inject(carrier, context=None, setter=default_setter) writes the current (or given) context into a dict-like carrier; propagate.extract(carrier, context=None, getter=default_getter) returns a Context. Default propagators are tracecontext and baggage (W3C traceparent, tracestate, baggage). The docs show HTTP headers; using AMQP message headers as the carrier is not shown (UNVERIFIED but the carrier is any mapping with a matching getter/setter).
url: https://opentelemetry.io/docs/languages/python/propagation/
version: docs main, source file content/en/docs/languages/python/propagation.md
fetched: 2026-12-14
quote: "First, on the sending service, inject the current `context`:"
quote2: "On the receiving service, extract `context`, for example, from parsed HTTP"
note: Code: PY/opentelemetry-api/src/opentelemetry/propagate/__init__.py L66 (extract), L87 (inject); default "tracecontext,baggage" at L157. Docs example for the receiver: `ctx = TraceContextTextMapPropagator().extract(carrier=carrier)` (propagation.md L92) where the carrier is a dict with key 'traceparent'. Use the returned ctx as `context=` of start_span.

## P5 Resource and schema_url

### py-8 service.name on the Resource, schema_url on Resource and on get_tracer
claim: service.name is set on a Resource passed to TracerProvider; the docs say it is required for most backends. Resource.create(attributes, schema_url=None) and TracerProvider.get_tracer(instrumenting_module_name, instrumenting_library_version=None, schema_url=None, attributes=None) both accept a schema_url. Resource schema_url lands in ResourceSpans.schema_url and the tracer schema_url in ScopeSpans.schema_url (proto comments, see otlp-proto.md).
url: https://opentelemetry.io/docs/languages/python/exporters/
version: docs main, source file content/en/docs/languages/python/exporters.md
fetched: 2026-12-14
quote: "# Service name is required for most backends"
quote2 (docs code): "tracerProvider = TracerProvider(resource=resource)"
note: Signatures: PY/opentelemetry-sdk/src/opentelemetry/sdk/trace/__init__.py L1462-L1466 (get_tracer) and PY/opentelemetry-sdk/src/opentelemetry/sdk/resources/__init__.py L182-L184 (Resource.create). Same docs page wires BatchSpanProcessor(OTLPSpanExporter(...)) (exporters.md L62). Import paths shown there: opentelemetry.exporter.otlp.proto.http.trace_exporter.OTLPSpanExporter and opentelemetry.exporter.otlp.proto.grpc.trace_exporter.OTLPSpanExporter.

## Unverified / not stated
- Plain ThreadPoolExecutor.submit context copying (py-6).
- AMQP headers as a propagation carrier (py-7).
- Env var name for max_export_batch_size (py-3).
