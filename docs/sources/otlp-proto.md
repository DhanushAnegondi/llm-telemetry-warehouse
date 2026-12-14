# Source cards: OTLP protobuf trace messages and Python decode (O1)
Fetched 2026-12-14. Proto files read at tag v1.12.0 of github.com/open-telemetry/opentelemetry-proto (latest release; its release date is unverified).
Python package: opentelemetry-proto 1.46.1 on PyPI, source in github.com/open-telemetry/opentelemetry-python tag v1.46.1.
Quotes from .proto comments drop the leading `//` markers. Base: PROTO = https://github.com/open-telemetry/opentelemetry-proto/blob/v1.12.0/opentelemetry/proto

### proto-1 envelope: ExportTraceServiceRequest -> resource_spans
claim: The collector's trace payload message is ExportTraceServiceRequest (package opentelemetry.proto.collector.trace.v1) with one repeated field, resource_spans = 1. Several ResourceSpans appear when the sender is an intermediary that batched data from several origins.
url: https://github.com/open-telemetry/opentelemetry-proto/blob/v1.12.0/opentelemetry/proto/collector/trace/v1/trace_service.proto#L34
version: v1.12.0
fetched: 2026-12-14
quote: "repeated opentelemetry.proto.trace.v1.ResourceSpans resource_spans = 1;"
note: Comment above the field: "For data coming from a single resource this array will typically contain one element." The message is also the request of rpc Export(ExportTraceServiceRequest) (L31). The trace.proto file also defines TracesData (L38) with the same resource_spans shape - the "data" form for files, whereas the request form is what the collector puts on the wire. That the rabbitmq exporter body is exactly this request message: see otel-collector.md col-8 (UNVERIFIED wording; marshaler is ptrace.ProtoMarshaler).

### proto-2 nesting and schema_url location
claim: ResourceSpans { Resource resource = 1; repeated ScopeSpans scope_spans = 2; string schema_url = 3 }. ScopeSpans { InstrumentationScope scope = 1; repeated Span spans = 2; string schema_url = 3 }. Two schema_url fields: ResourceSpans.schema_url applies to the resource only; ScopeSpans.schema_url applies to the scope and all spans and span events inside it. So the genai schema_url set on get_tracer(schema_url=...) lands in ScopeSpans.schema_url, the Resource schema_url in ResourceSpans.schema_url.
url: https://github.com/open-telemetry/opentelemetry-proto/blob/v1.12.0/opentelemetry/proto/trace/v1/trace.proto#L62
version: v1.12.0
fetched: 2026-12-14
quote: "This schema_url applies to the data in the "resource" field. It does not apply to the data in the "scope_spans" field which have their own schema_url field."
quote2 (L81-L83): "This schema_url applies to the data in the "scope" field and all spans and span"
note: Field lines in trace.proto: resource L53, scope_spans L56, scope L72, spans L75, schema_url L64 and L83. Resource attributes (service.name) are in Resource.attributes (opentelemetry/proto/resource/v1/resource.proto, not read: UNVERIFIED field number).

### proto-3 Span fields and types
claim: Span fields: trace_id bytes = 1 (16 bytes), span_id bytes = 2 (8 bytes), parent_span_id bytes = 4, name string = 5, kind SpanKind = 6, start_time_unix_nano fixed64 = 7, end_time_unix_nano fixed64 = 8, attributes repeated KeyValue = 9, Status status = 15. All-zero or wrong-length trace_id/span_id are invalid. Times are Unix epoch nanoseconds (fixed64, so a Python int, not float). SpanKind values: UNSPECIFIED 0, INTERNAL 1, SERVER 2, CLIENT 3, PRODUCER 4, CONSUMER 5.
url: https://github.com/open-telemetry/opentelemetry-proto/blob/v1.12.0/opentelemetry/proto/trace/v1/trace.proto#L96
version: v1.12.0
fetched: 2026-12-14
quote: "The ID is a 16-byte array. An ID with all zeroes OR of length other than 16 bytes is considered invalid"
quote2 (L190-L194): "Value is UNIX Epoch time in nanoseconds since 00:00:00 UTC on 1 January 1970. This field is semantically required and it is expected that end_time >= start_time."
note: span_id is 8 bytes (L99-L104). Field lines: parent_span_id L113, name L151, kind L186, start L194, end L202, attributes L215, status L307. Events and links (L230-L269) have their own attributes and trace_id/span_id.

### proto-4 attributes: KeyValue and AnyValue
claim: attributes are repeated KeyValue { string key = 1; AnyValue value }. AnyValue is a oneof: string_value, bool_value, int_value (int64), double_value, array_value (ArrayValue), kvlist_value (KeyValueList), bytes_value. In Python read the set branch with value.WhichOneof("value"). A GenAI message attribute of type "any" (gen_ai.input.messages in genai v0.1.0) arrives as array_value/kvlist_value, a plain string only for older JSON-string instrumentation.
url: https://github.com/open-telemetry/opentelemetry-proto/blob/v1.12.0/opentelemetry/proto/common/v1/common.proto#L28
version: v1.12.0
fetched: 2026-12-14
quote: "message AnyValue {"
quote2 (L31-L38): "oneof value { string string_value = 1; bool bool_value = 2; int64 int_value = 3; double double_value = 4; ArrayValue array_value = 5; KeyValueList kvlist_value = 6; bytes bytes_value = 7;"
note: KeyValue at L79 with `string key = 1;` at L82. KeyValue.value is `AnyValue value = 2;` (common.proto L85). WhichOneof is the protobuf library API (not documented on an OTel page): UNVERIFIED against an allowed domain; test it.

### proto-5 Status and code enum
claim: Span.status is Status { string message = 2; StatusCode code }, with STATUS_CODE_UNSET = 0, STATUS_CODE_OK = 1, STATUS_CODE_ERROR = 2. Absent status means unset (code 0).
url: https://github.com/open-telemetry/opentelemetry-proto/blob/v1.12.0/opentelemetry/proto/trace/v1/trace.proto#L325
version: v1.12.0
fetched: 2026-12-14
quote: "STATUS_CODE_UNSET = 0; ... STATUS_CODE_OK = 1; ... STATUS_CODE_ERROR = 2;"
note: Quote is the three enum lines L335, L338, L340 (the comments between them elided with "..."); message field at L328, enum at L333. Field is `StatusCode code = 3;` (L344).

### proto-6 decode in Python
claim: Package opentelemetry-proto (1.46.1, imports as opentelemetry.proto) ships the generated classes. Request class: opentelemetry.proto.collector.trace.v1.trace_service_pb2.ExportTraceServiceRequest. Trace messages: opentelemetry.proto.trace.v1.trace_pb2 (ResourceSpans, ScopeSpans, Span, Status). AnyValue/KeyValue: opentelemetry.proto.common.v1.common_pb2. Decode with a protobuf library call on the body (req = ExportTraceServiceRequest(); req.ParseFromString(body)); iterate req.resource_spans[i].scope_spans[j].spans[k]. The generated-file paths are verified; the ParseFromString call is protobuf-library behaviour and is UNVERIFIED against OTel docs. OTLP/JSON bodies (otlp_json encoding) are not protobuf and need a JSON parse: the opentelemetry-proto-json package exists in the same repo (not read).
url: https://github.com/open-telemetry/opentelemetry-python/blob/v1.46.1/opentelemetry-proto/src/opentelemetry/proto/collector/trace/v1/trace_service_pb2.py
version: 1.46.1
fetched: 2026-12-14
quote: "opentelemetry-proto/src/opentelemetry/proto/collector/trace/v1/trace_service_pb2.py" (path listed in the git tree at tag v1.46.1; also trace/v1/trace_pb2.py and trace_pb2.pyi)
note: Tree listing via GitHub git trees API at tag v1.46.1; the quote is a repository path, not prose. protobuf requirement ">=5.0, < 8.0" (opentelemetry-proto/pyproject.toml L29). Install name on PyPI: opentelemetry-proto 1.46.1 (see otel-python.md py-1).

## Unverified / not stated
- Wire body of the rabbitmq exporter equals ExportTraceServiceRequest (inferred, see otel-collector.md col-8).
- Resource.attributes field number (not needed with generated classes).
- ParseFromString / WhichOneof usage (protobuf library, outside the allowed doc sources).
