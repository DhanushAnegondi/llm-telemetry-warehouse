# Source cards: OpenTelemetry GenAI semantic conventions (G1)
Fetched 2026-12-14. Quotes copied from the raw markdown at the pinned git tags below (line breaks inside a quote collapsed to spaces).
Pins: github.com/open-telemetry/semantic-conventions-genai tag v0.1.0 (released 2026-11-21, latest release on 2026-12-14; GitHub releases API);
github.com/open-telemetry/semantic-conventions tag v1.46.0 (released 2026-12-14, only a deprecated stub for gen_ai now).
Base URLs: GAI = https://github.com/open-telemetry/semantic-conventions-genai/blob/v0.1.0 ; SC = https://github.com/open-telemetry/semantic-conventions/blob/v1.46.0

## G1 Where the conventions live, status, schema_url

### genai-1 conventions moved to their own repo
claim: GenAI conventions are no longer maintained in semantic-conventions; they live in semantic-conventions-genai, first standalone release v0.1.0 (changes counted from semantic-conventions v1.41.0).
url: https://github.com/open-telemetry/semantic-conventions-genai/blob/v0.1.0/CHANGELOG.md
version: v0.1.0
fetched: 2026-12-14
quote: "First standalone release of the GenAI semantic conventions."
quote2: "the last release before GenAI conventions moved to this repository."
note: Old repo v1.46.0 keeps only stubs: docs/gen-ai/gen-ai-spans.md says "This page has moved and is no longer maintained in this repository." and every gen_ai.* attribute in docs/registry/attributes/gen-ai.md (SC) is marked deprecated "Moved". "Moved" signifies a relocation, not a rename; but the standalone release also changes some names (e.g. cache creation -> cache write, workflow name -> agent name; see genai-11 and https://github.com/open-telemetry/semantic-conventions-genai/blob/v0.1.0/CHANGELOG.md). Check the v0.1.0 changelog per attribute.

### genai-2 status is Development
claim: The whole GenAI area is Development status (not stable); names can still change between releases.
url: https://github.com/open-telemetry/semantic-conventions-genai/blob/v0.1.0/docs/gen-ai/README.md
version: v0.1.0
fetched: 2026-12-14
quote: "**Status**: [Development][DocumentStatus]"

### genai-3 schema_url
claim: The repo manifest declares schema_url https://opentelemetry.io/schemas/semconv-genai-dev/0.1.0-dev, stability development, depending on core semconv schema 1.45.0.
url: https://github.com/open-telemetry/semantic-conventions-genai/blob/v0.1.0/model/manifest.yaml
version: v0.1.0
fetched: 2026-12-14
quote: "schema_url: https://opentelemetry.io/schemas/semconv-genai-dev/0.1.0-dev"
note: UNVERIFIED which schema_url a given instrumentation library writes into scope/resource schema_url, or that the URL above resolves. Before v1.41.0 the schema_url was the core one (https://opentelemetry.io/schemas/<semconv version>) - the docs in this run do not state that; treat as unverified. Ingest should not key on schema_url alone; also key on attribute presence (see genai-12).

## G2 Spans: names, operation names, provider, models

### genai-4 inference span name and kind
claim: Inference span is `gen_ai.client.inference`; name SHOULD be "{gen_ai.operation.name} {gen_ai.request.model}" (e.g. "chat gpt-4"); kind SHOULD be CLIENT, MAY be INTERNAL for in-process models.
url: https://github.com/open-telemetry/semantic-conventions-genai/blob/v0.1.0/docs/gen-ai/client-inference.md#L65
version: v0.1.0
fetched: 2026-12-14
quote: "**Span name** SHOULD be `{gen_ai.operation.name} {gen_ai.request.model}`."
quote2: "**Span kind** SHOULD be `CLIENT` and MAY be set to `INTERNAL` on spans representing call to models running in the same process."

### genai-5 gen_ai.operation.name values
claim: Registry values include chat, text_completion, generate_content, embeddings, execute_tool, invoke_agent, create_agent, invoke_workflow, plan, retrieval, realtime_inference (all Development). gen_ai.operation.name and gen_ai.provider.name are Required on the inference span; gen_ai.request.model is Conditionally Required (if available).
url: https://github.com/open-telemetry/semantic-conventions-genai/blob/v0.1.0/docs/registry/attributes/gen-ai.md#L494
version: v0.1.0
fetched: 2026-12-14
quote: "`execute_tool` | Execute a tool"
quote2: "`invoke_agent` | Invoke GenAI agent"
note: Requirement levels from docs/gen-ai/client-inference.md rows at L77, L78, L85.

### genai-6 execute_tool and invoke_agent span names, tool attributes
claim: Tool span name is "execute_tool {gen_ai.tool.name}"; agent span name is "invoke_agent {gen_ai.agent.name}" when the agent name is available. gen_ai.tool.name is Required; gen_ai.tool.call.id, gen_ai.tool.type, gen_ai.tool.description are Conditionally Required/Recommended; gen_ai.tool.call.arguments and gen_ai.tool.call.result are Opt-In.
url: https://github.com/open-telemetry/semantic-conventions-genai/blob/v0.1.0/docs/gen-ai/execute-tool.md#L58
version: v0.1.0
fetched: 2026-12-14
quote: "**Span name** SHOULD be `execute_tool {gen_ai.tool.name}`."
quote2 (client-invoke-agent.md L60): "**Span name** SHOULD be `invoke_agent {gen_ai.agent.name}` if `gen_ai.agent.name` is readily available."
note: Attribute rows at execute-tool.md L75-L83. Registry text for gen_ai.tool.name: "Name of the tool utilized by the agent."

### genai-7 provider name replaces gen_ai.system
claim: gen_ai.system was renamed gen_ai.provider.name in semantic-conventions v1.37.0 (breaking). Well-known values in v0.1.0 include openai, anthropic, aws.bedrock, azure.ai.openai, gcp.gemini, gcp.vertex_ai, gcp.gen_ai, mistral, ollama. v0.1.0 also renamed value mistral_ai to mistral.
url: https://github.com/open-telemetry/semantic-conventions/blob/v1.46.0/CHANGELOG.md#L944
version: semantic-conventions v1.37.0 changelog entry (file at tag v1.46.0)
fetched: 2026-12-14
quote: "Rename `gen_ai.system` to `gen_ai.provider.name`"
quote2 (genai changelog): "Rename the `gen_ai.provider.name` value `mistral_ai` to `mistral` to match Mistral's brand name."
note: Same v1.37.0 entry: "Remove `gen_ai` prefix from `gen_ai.openai.*` attributes." and az.ai.* values became azure.ai.* (e.g. az.ai.openai -> azure.ai.openai). Deprecated gen_ai.system is still listed at SC model/gen-ai/deprecated/registry-deprecated.yaml#L65 (v1.46.0). Provider value list: GAI docs/registry/attributes/gen-ai.md L540-L554.

### genai-8 model attributes, finish reasons, response id
claim: gen_ai.request.model (Conditionally Required if available), gen_ai.response.model (Recommended), gen_ai.response.id (Recommended), gen_ai.response.finish_reasons (Recommended, string[], one per generation, e.g. ["stop"]). Per-message finish_reason inside gen_ai.output.messages is deprecated.
url: https://github.com/open-telemetry/semantic-conventions-genai/blob/v0.1.0/docs/gen-ai/client-inference.md#L99
version: v0.1.0
fetched: 2026-12-14
quote: "Array of reasons the model stopped generating tokens, corresponding to each generation received."
quote2 (CHANGELOG.md): "Deprecate `gen_ai.output.messages[].finish_reason` in favor of `gen_ai.response.finish_reasons`."

### genai-9 conversation id
claim: gen_ai.conversation.id is Conditionally Required only if the library or app already has one; instrumentations SHOULD NOT populate it when none is available (RFC keyword SHOULD NOT, not MUST NOT; an invented UUID, trace id or content hash is discouraged). A warehouse surrogate key belongs in a separate field of our own.
url: https://github.com/open-telemetry/semantic-conventions-genai/blob/v0.1.0/docs/gen-ai/client-inference.md#L80
version: v0.1.0
fetched: 2026-12-14
quote: "When no identifier for the conversation is available, instrumentations SHOULD NOT populate conversation id."

## G3 Token usage, including cache

### genai-10 usage attributes and cache attribute names
claim: Span attributes are gen_ai.usage.input_tokens and gen_ai.usage.output_tokens (Recommended, int). Cache attributes are gen_ai.usage.cache_read.input_tokens and gen_ai.usage.cache_write.input_tokens (Recommended when available and non-zero). input_tokens INCLUDES cached tokens, so cache tokens are a subset of input, not additive. Reasoning tokens are gen_ai.usage.reasoning.output_tokens and are included in output_tokens. Per-modality variants exist (gen_ai.usage.text|image|audio.*).
url: https://github.com/open-telemetry/semantic-conventions-genai/blob/v0.1.0/docs/registry/attributes/gen-ai.md#L439
version: v0.1.0
fetched: 2026-12-14
quote: "The value SHOULD be included in `gen_ai.usage.input_tokens`."
quote2 (L449, input_tokens): "This value SHOULD include cached tokens and input tokens of all modalities."
note: Quote is the note on cache_read and cache_write. Span rows: client-inference.md L106-L116. The reasoning rule is note [30]/[29] in client-inference.md L266-L276 ("This value SHOULD include reasoning tokens and tokens of all modalities." for output_tokens).

### genai-11 cache_creation renamed to cache_write
claim: Earlier name gen_ai.usage.cache_creation.input_tokens is renamed gen_ai.usage.cache_write.input_tokens in v0.1.0 (breaking); the old name is listed as deprecated in the v1.46.0 deprecated registry. Ingest must accept both. Also gen_ai.usage.prompt_tokens (old input) appears in the deprecated list.
url: https://github.com/open-telemetry/semantic-conventions-genai/blob/v0.1.0/CHANGELOG.md
version: v0.1.0
fetched: 2026-12-14
quote: "Rename `gen_ai.usage.cache_creation.input_tokens` to `gen_ai.usage.cache_write.input_tokens`."
note: Deprecated entries: semantic-conventions v1.46.0 model/gen-ai/deprecated/registry-deprecated.yaml L19 (usage.prompt_tokens) and L608 (usage.cache_creation.input_tokens). Which release first introduced the cache_* span attributes is UNVERIFIED (not read from changelog history).

## G4 Content recording and version mapping

### genai-12 content is opt-in
claim: Instructions, input and output content SHOULD NOT be captured by default, and instrumentations SHOULD provide an opt-in (SHOULD, not MUST). OTEL_INSTRUMENTATION_GENAI_CAPTURE_CONTENT is a recommended configuration for instrumentations that support env configuration; its default NO_CONTENT, opt-in values SPAN_ONLY, EVENT_ONLY, SPAN_AND_EVENT. Governed attributes: gen_ai.input.messages, gen_ai.output.messages, gen_ai.system_instructions, gen_ai.tool.call.arguments, gen_ai.tool.call.result, gen_ai.retrieval.query.text, gen_ai.prompt.variables. gen_ai.tool.definitions is separately Opt-In and outside this env setting (gen_ai.tool.definitions_ref also exists). Content can alternatively be stored externally and referenced via gen_ai.input.messages_ref, gen_ai.output.messages_ref, gen_ai.system_instructions_ref.
url: https://github.com/open-telemetry/semantic-conventions-genai/blob/v0.1.0/docs/gen-ai/gen-ai-spans.md#capturing-instructions-inputs-and-outputs
version: v0.1.0
fetched: 2026-12-14
quote: "OpenTelemetry instrumentations SHOULD NOT capture them by default, but SHOULD provide an option for users to opt in."
quote2 (CHANGELOG.md, v0.1.0): "`OTEL_INSTRUMENTATION_GENAI_CAPTURE_CONTENT` defaults to `NO_CONTENT`. Use `SPAN_ONLY`, `EVENT_ONLY`, or `SPAN_AND_EVENT` to opt in to content capture."
note: Warning on the attribute: "This attribute is likely to contain sensitive information including user/PII data." (client-inference.md L292). Redaction belongs in the collector or before export; the conventions do not define it.

### genai-13 events replaced by attributes (v1.37.0), event still exists
claim: Before semantic-conventions v1.37.0 chat history was one event per message (gen_ai.system.message, gen_ai.user.message, gen_ai.assistant.message, gen_ai.tool.message, gen_ai.choice). From v1.37.0: attributes gen_ai.system_instructions, gen_ai.input.messages, gen_ai.output.messages on the span, or on the event gen_ai.client.inference.operation.details. The five old events are deprecated.
url: https://github.com/open-telemetry/semantic-conventions/blob/v1.46.0/CHANGELOG.md#L931
version: semantic-conventions v1.37.0 changelog entry (file at tag v1.46.0)
fetched: 2026-12-14
quote: "Instead of per-message events, we now have `gen_ai.system_instructions`, `gen_ai.input.messages`, and `gen_ai.output.messages` attributes that can appear on GenAI spans or the new `gen_ai.client.inference.operation.details` event."
quote2: "`gen_ai.choice` event (use `gen_ai.output.messages` attribute instead)"
note: The event is a log record (Logs signal), so a spans-only pipeline never sees it; the current event page says events are "in-development and not yet available in some languages" (client-inference.md L928).

### genai-14 content value shape: structured, not JSON string
claim: In v0.1.0 gen_ai.input.messages / output.messages / system_instructions are structured AnyValue validated against JSON schemas: input and output messages are arrays of message objects with role and parts; system_instructions is an array of parts such as {type: "text", content: "..."} (not role/parts messages). The JSON-string fallback on spans was removed in v0.1.0; older conventions expressly allowed it (v1.41.0 gen-ai-spans.md), so ingest should accept both string (parse JSON) and structured values. Schemas: model/gen-ai/gen-ai-system-instructions.json at v0.1.0.
url: https://github.com/open-telemetry/semantic-conventions-genai/blob/v0.1.0/CHANGELOG.md
version: v0.1.0
fetched: 2026-12-14
quote: "Require structured values for JSON-schema-defined attributes on spans and events, removing the JSON-string fallback for spans."
quote2 (client-inference.md L295): "This attribute MUST be recorded as an [AnyValue](https://opentelemetry.io/docs/specs/otel/common/#anyvalue) conforming to its [JSON schema]"
note: Schemas: GAI model/gen-ai/gen-ai-input-messages.json, gen-ai-output-messages.json. Message shape (role, parts[type, content / tool_call id,name,arguments / tool_call_response id,result]) is shown in the registry example for gen_ai.input.messages.

## Unverified / not stated
- Exact schema_url written by instrumentation libraries (genai-3).
- First release that introduced gen_ai.usage.cache_read.input_tokens / cache_creation on spans (genai-11).
- Whether OpenTelemetry Python GenAI instrumentation (opentelemetry-instrumentation-*) emits v0.1.0 names or v1.37-era names: unverified; the semantic-convention docs cannot prove what a particular instrumentor emits.
- Actual emitted schema_url: the manifest only declares the registry schema (genai-3); the emitted value depends on the instrumentation: unverified.
