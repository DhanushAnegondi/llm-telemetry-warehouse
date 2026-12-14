# Source cards: OpenTelemetry Collector (contrib) (C1)
Fetched 2026-12-14. All READMEs and code read at tag v0.167.0 of github.com/open-telemetry/opentelemetry-collector-contrib (release 2026-12-10),
github.com/open-telemetry/opentelemetry-collector (processors in core, tag v0.167.0) and github.com/open-telemetry/opentelemetry-collector-releases (tag v0.167.0, release 2026-12-11).
Quotes drop markdown link syntax and YAML `#` comment markers. Base: CC = https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/v0.167.0 ; CORE = https://github.com/open-telemetry/opentelemetry-collector/blob/v0.167.0 ; REL = https://github.com/open-telemetry/opentelemetry-collector-releases

## C1 Release and image

### col-1 latest release and image tag
claim: Latest otelcol-contrib release is v0.167.0. The release config publishes the Docker image otel/opentelemetry-collector-contrib with tag {{ .Version }}, which for v0.167.0 is 0.167.0 (derived from the template; that the tag exists on Docker Hub was not checked: unverified). Also published at ghcr.io/open-telemetry/opentelemetry-collector-releases/opentelemetry-collector-contrib.
url: https://github.com/open-telemetry/opentelemetry-collector-releases/blob/v0.167.0/distributions/otelcol-contrib/.goreleaser.yaml#L366
version: v0.167.0
fetched: 2026-12-14
quote: "- name_template: otel/opentelemetry-collector-contrib:{{ .Version }}"
note: Release tag from https://github.com/open-telemetry/opentelemetry-collector-releases/releases (API: tag_name v0.167.0, 2026-12-11).

### col-2 contrib image is scratch with no shell
claim: The contrib image is built FROM scratch with only the binary and CA certs, ENTRYPOINT /otelcol-contrib, default config /etc/otelcol-contrib/config.yaml, EXPOSE 4317 4318 55679. A compose healthcheck therefore cannot run curl/wget/sh inside it; probe 13133 from another container or the host. (Consequence derived from the Dockerfile, not stated in prose.)
url: https://github.com/open-telemetry/opentelemetry-collector-releases/blob/main/distributions/otelcol-contrib/Dockerfile
version: main on 2026-12-14 (not pinned to a tag)
fetched: 2026-12-14
quote: "FROM scratch"
quote2: "ENTRYPOINT ["/otelcol-contrib"] CMD ["--config", "/etc/otelcol-contrib/config.yaml"]"

### col-3 health_check extension
claim: Extension health_check listens on localhost:13133 by default, path "/" , and responds with a static body `{}` override option response_body. localhost inside a container is unreachable from outside: set endpoint 0.0.0.0:13133. The shipped default config enables it as `health_check:` and lists it under service.extensions.
url: https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/v0.167.0/extension/healthcheckextension/README.md
version: v0.167.0
fetched: 2026-12-14
quote: "`endpoint` (default = localhost:13133): Address to publish the health check status."
quote2: "`path` (default = "/"): Specifies the path to be configured for the health check server."
note: README (L19-L27, L71-L89) says the extension is migrating to component status reporting behind feature gate extension.healthcheck.useComponentStatus, default disabled. Docs example maps `13133:13133 # health_check extension` in https://opentelemetry.io/docs/collector/install/docker/ (source content/en/docs/collector/install/docker.md, Docker Compose section).

## C2 RabbitMQ exporter (alpha)

### col-4 stability and what it does
claim: rabbitmq exporter is alpha for traces, metrics and logs, ships in contrib only, publishes over AMQP 0.9.1, and does NOT create exchanges, queues or bindings.
url: https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/v0.167.0/exporter/rabbitmqexporter/README.md
version: v0.167.0
fetched: 2026-12-14
quote: "| Stability     | [alpha]: traces, metrics, logs   |"
quote2 (L20): "This component expects that exchanges, queues, and bindings already exist - they are not currently created by this component."

### col-5 config keys, routing key, exchange, durable
claim: Keys: connection.{endpoint (required), vhost, auth.plain.{username (required), password}, tls, name}, routing.{routing_key, exchange}, durable, encoding_extension, retry_on_failure.enabled. routing_key defaults to otlp_spans for traces. With no exchange the default exchange is used, which routes to the queue whose name equals the routing key; only direct exchanges are supported. durable defaults to true.
url: https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/v0.167.0/exporter/rabbitmqexporter/README.md#L34
version: v0.167.0
fetched: 2026-12-14
quote: "`routing_key` (default = otlp_spans for traces, otlp_metrics for metrics, otlp_logs for logs)"
quote2 (L37): "`durable` (default = true): Whether to instruct RabbitMQ to make messages durable by writing to disk"
note: Keys in code but missing from the README: connection.connection_timeout (default 10s), connection.heartbeat (default 5s), connection.publish_confirmation_timeout (default 5s): CC/exporter/rabbitmqexporter/config.go L29-L31 and factory.go L23-L25, L51-L57.

### col-6 publisher confirms: yes (source, not README)
claim: Each publish opens a new AMQP channel, enables confirm mode (channel.Confirm), publishes with mandatory=true, and waits for the broker ack. A nack or a confirmation timeout (publish_confirmation_timeout, default 5s) returns an error, which goes to retry_on_failure if enabled. delivery mode is Persistent when durable=true, else Transient. The README does not mention confirms.
url: https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/v0.167.0/exporter/rabbitmqexporter/internal/publisher/publisher.go#L80
version: v0.167.0
fetched: 2026-12-14
quote: "err = channel.Confirm(false)"
quote2 (L109): "err := errors.New("received nack from rabbitmq publishing confirmation")"
note: Publish call at L92: `channel.PublishWithDeferredConfirmWithContext(ctx, message.Exchange, message.RoutingKey, true, false, ...)` (mandatory=true, immediate=false). Per-publish channel creation is a code comment at L64-L66 ("This could later be optimized to re-use channels"): expect throughput limits.

### col-7 retry and queueing
claim: retry_on_failure is disabled by default (enabled=false). The exporter wires exporterhelper.WithRetry only: no WithQueue/sending_queue in factory.go, so there is no exporter-side queue config; a failed export is surfaced to the pipeline.
url: https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/v0.167.0/exporter/rabbitmqexporter/README.md#L39
version: v0.167.0
fetched: 2026-12-14
quote: "`retry_on_failure`: - `enabled` (default = false)"
note: Code: factory.go L47-L50 (Enabled: false) and L83 (exporterhelper.WithRetry). Absence of WithQueue is read from grep on factory.go (traces constructor L75-L83); the behaviour on a failed export with retry disabled (drop vs back-pressure to receiver) is UNVERIFIED.

### col-8 encoding
claim: Default encoding is OTLP protobuf. A different encoding is chosen by naming an encoding extension in encoding_extension; the README example sets the otlp_encoding extension to protocol otlp_json. The marshaler falls back to ptrace.ProtoMarshaler when no extension is set. A traces message body is therefore a serialized ExportTraceServiceRequest (see otlp-proto.md; the README does not name the message type: UNVERIFIED wording, ptrace.ProtoMarshaler is the pdata OTLP request marshaler).
url: https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/v0.167.0/exporter/rabbitmqexporter/README.md#L38
version: v0.167.0
fetched: 2026-12-14
quote: "`encoding_extension`: (defaults to OTLP protobuf format)"
quote2 (L55-L57): "otlp_encoding/rabbitmq: protocol: otlp_json"
note: marshaler.go L24 `tracesMarshaler ptrace.Marshaler = &ptrace.ProtoMarshaler{}`. The literal string for the protobuf protocol value of the otlp_encoding extension is not shown in this README (UNVERIFIED; check extension/encoding/otlpencodingextension README before using).

### col-9 stream queue via default exchange
claim: Not stated. The README says the default exchange routes to a queue named like the routing key and that queues must pre-exist; it never mentions stream queues (x-queue-type=stream). UNVERIFIED whether publishing to a pre-declared stream works; the code uses plain basic.publish with mandatory=true, which RabbitMQ streams accept per rabbitmq.com, but the integration test (integration_test.go at v0.167.0, read in the fact-check) declares an ordinary queue with nil arguments, so it gives no stream coverage. RabbitMQ docs support standard routing to a correctly declared stream (see rabbitmq cards). Verify with a real run (M-level test), do not assume.
url: https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/v0.167.0/exporter/rabbitmqexporter/README.md#L36
version: v0.167.0
fetched: 2026-12-14
quote: "If omitted, the default exchange is used which routes to a queue with the same as the routing key."
note: Pages checked: exporter README, config.go, factory.go, internal/publisher/publisher.go, marshaler.go. integration_test.go was read by the fact-checker: ordinary queue only, no stream coverage.

## C3 Processors

### col-10 redaction processor
claim: Traces are beta (logs, metrics alpha). allowed_keys fails closed: empty list removes ALL attributes unless allow_all_keys: true. blocked_values is a list of regexes applied in listed order to values of allowed attributes; a match masks the matching part with a fixed-length run of asterisks. allowed_values exempts matches. summary: debug (counts and key names), info (counts only), silent (nothing). hash_function (e.g. md5) hashes instead of masking. Summary attributes added to the record: redaction.redacted.count, redaction.redacted.keys, redaction.masked.count, redaction.masked.keys, redaction.ignored.count.
url: https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/v0.167.0/processor/redactionprocessor/README.md#L88
version: v0.167.0
fetched: 2026-12-14
quote: "If the value matches the regular expression for a blocked value only, the matching part of the value is masked with a fixed length of asterisks."
quote2 (L89-L90): "allow_all_keys is a flag that disables the allowed_keys list when set to true. The list of blocked_values is applied regardless."
note: Summary attribute table at README L248-L258; ignored_keys / ignored_key_patterns exempt keys. UNVERIFIED: whether blocked_values reaches inside non-string span attribute values (AnyValue map/array such as gen_ai.input.messages in genai v0.1.0); the README only describes string attribute values for spans and map bodies for logs. Test it on the real payload before trusting it; fallback below.

### col-11 transform processor as the alternative
claim: transform processor (stable for traces, metrics, logs) runs OTTL statements, e.g. replace_pattern on one attribute, replace_all_patterns on a map, delete_matching_keys by regex; use it for targeted masking or to delete content attributes (gen_ai.input.messages etc.) before export.
url: https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/v0.167.0/processor/transformprocessor/README.md#L109
version: v0.167.0
fetched: 2026-12-14
quote: "replace_pattern(span.attributes["process.command_line"], "password\\=[^\\s]*(\\s?)", "password=***")"
quote2 (L600): "delete_matching_keys(resource.attributes, "(?i).*myRegex.*") where metric.name == "system.memory.usage""
note: Stability table L5-L6 ("[stable]: traces, metrics, logs"). OTTL span context path syntax in this README uses `span.attributes[...]`. Whether replace_pattern works on a non-string (map/array) attribute: UNVERIFIED.

### col-12 memory_limiter first; batch processor is deprecated in v0.167.0
claim: memory_limiter should be the first processor in every pipeline so back-pressure reaches receivers; recommended spike_limit_mib is about 20% of limit_mib; set GOMEMLIMIT to 80% of the hard limit. The batch processor "should be defined in the pipeline after the memory_limiter as well as any sampling processors" - but in v0.167.0 the batch processor is marked deprecated for traces, metrics and logs in favour of exporter-level sending_queue.batch or the queue_batch processor. The rabbitmq exporter has no sending_queue (col-7), so for it the pipeline-level batch (or queue_batch) is the only batching: confirm queue_batch's status before choosing (UNVERIFIED, not read).
url: https://github.com/open-telemetry/opentelemetry-collector/blob/v0.167.0/processor/memorylimiterprocessor/README.md#L79
version: v0.167.0
fetched: 2026-12-14
quote: "the best practice is to add it as the first processor in a pipeline. This is to ensure that backpressure can be sent to applicable receivers"
quote2 (batch README L39-L41): "The batch processor should be defined in the pipeline after the `memory_limiter` as well as any sampling processors."
quote3 (batch README L5): "**The `batch` processor is deprecated for traces, metrics, and logs.**"
note: Batch README: https://github.com/open-telemetry/opentelemetry-collector/blob/v0.167.0/processor/batchprocessor/README.md. Redaction/transform placement relative to batch is not stated in these READMEs; batch's own text implies "after any data drops". Order to build on: memory_limiter, redaction/transform, (sampling), batch, exporter.

### col-13 tail_sampling needs all spans of a trace on one collector
claim: Tail sampling (beta for traces) keeps spans in memory until a decision (decision_wait default 30s), so every span of a trace MUST reach the same collector instance; with several collectors route by trace ID first.
url: https://github.com/open-telemetry/opentelemetry-collector-contrib/blob/v0.167.0/processor/tailsamplingprocessor/README.md#L18
version: v0.167.0
fetched: 2026-12-14
quote: "All spans for a given trace MUST be received by the same collector instance for effective sampling decisions."
quote2 (L57): "`decision_wait` (default = 30s): Time before timer handling for a trace."
note: Statefulness warning at L25 links to the scaling guide; the guide itself (opentelemetry.io/docs/collector/scaling/) was fetched but a "tail_sampling" phrase did not match, so the load-balancing exporter recommendation is UNVERIFIED here.

## Unverified / not stated
- Docker Hub tag 0.167.0 existence (col-1).
- Stream queue publishing (col-9).
- Behaviour with retry disabled on nack (col-7).
- Redaction / transform on non-string values (col-10, col-11).
- queue_batch processor stability (col-12).
- otlp_encoding protocol value for protobuf (col-8).
