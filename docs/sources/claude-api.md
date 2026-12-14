# Source cards: Claude API usage, prompt caching, prices (M0.2b)
Fetched 2026-12-14. Pages: platform.claude.com/docs (markdown via `.md` suffix). Quotes checked against the fetched markdown.
Provenance legend: DOCS = fetched page this run. SKILL = the claude-api skill's cached model table (dated 2026-11-03), not a docs page; used only as a cross-check.

### cl-1 usage fields
claim: usage has input_tokens, output_tokens, cache_creation_input_tokens, cache_read_input_tokens; cache_creation splits writes by TTL into ephemeral_5m_input_tokens and ephemeral_1h_input_tokens; total input = reads + creation + input_tokens.
url: https://platform.claude.com/docs/en/build-with-claude/prompt-caching
version: current page (DOCS)
fetched: 2026-12-14
quote: "The `cache_creation_input_tokens` field equals the sum of the values in the `cache_creation` object."
quote2: "total_input_tokens = cache_read_input_tokens + cache_creation_input_tokens + input_tokens"
quote3: "\"ephemeral_5m_input_tokens\": 148," / "\"ephemeral_1h_input_tokens\": 100"

### cl-2 minimum cacheable prefix
claim: Prompts shorter than the model minimum are not cached and no error is returned. 512 tokens for Claude Opus 5.5, Sonnet 5.5, Haiku 5.5 (also Fable 5.2/5.1/5, Mythos, Opus 5); 1,024 for Opus 4.8 / Sonnet 5 / Sonnet 4.6; 2,048 for Opus 4.7; 4,096 for Opus 4.6 / Haiku 4.5.
url: https://platform.claude.com/docs/en/build-with-claude/prompt-caching
version: current page (DOCS)
fetched: 2026-12-14
quote: "Shorter prompts cannot be cached, even if marked with `cache_control`."
quote2: "512 tokens for Claude Fable 5.2" (first item of the 512 list; Opus 5.5, Sonnet 5.5 and Haiku 5.5 are named later in the same list item)
note: The skill's own table does not carry minimums; this is DOCS only.

### cl-3 cache write and read multipliers
claim: 5-minute cache write = 1.25x base input, 1-hour write = 2x, cache read = 0.1x by default; Opus 5.5 and Sonnet 5.5 cache reads are 0.05x; Haiku 5.5 is 0.1x. Cache writes and reads stack with the batch discount.
url: https://platform.claude.com/docs/en/about-claude/pricing#model-pricing
version: current page (DOCS)
fetched: 2026-12-14
quote: "Cache write tokens with a 5-minute TTL are 1.25 times the base input tokens price."
quote2: "Cache write tokens with a 1-hour TTL are 2 times the base input tokens price." / "Cache hits and refreshes on Claude Opus 5.5 and Claude Sonnet 5.5 are priced at 0.05x the base input price."
quote3: "These multipliers stack with other pricing modifiers, including the Batch API discount and data residency."

### cl-4 prices per MTok (columns: base input | 5m cache write | 1h cache write | cache hit | output)
claim: claude-opus-5-5 4 / 5 / 8 / 0.20 / 20; claude-sonnet-5-5 2 / 2.50 / 4 / 0.10 / 10; claude-haiku-5-5 (prompt up to 100K tokens) 0.10 / 0.125 / 0.20 / 0.01 / 0.50, and over 100K tokens 0.50 / 0.625 / 1 / 0.05 / 2.50 (priced per request by total prompt length, cache tokens included). USD.
url: https://platform.claude.com/docs/en/about-claude/pricing#model-pricing
version: current page (DOCS); header row "Model | Base input tokens | 5m cache writes | 1h cache writes | Cache hits and refreshes | Output tokens"
fetched: 2026-12-14
quote: "| Claude Opus 5.5 | $4 / MTok | $5 / MTok | $8 / MTok | $0.20 / MTok<sup>2</sup> | $20 / MTok |"
quote2: "| Claude Sonnet 5.5 | $2 / MTok | $2.50 / MTok | $4 / MTok | $0.10 / MTok<sup>2</sup> | $10 / MTok |"
quote3: "| Claude Haiku 5.5 (for prompts up to 100,000 tokens) | $0.10 / MTok | $0.125 / MTok | $0.20 / MTok | $0.01 / MTok | $0.50 / MTok |"
quote4: "| Claude Haiku 5.5 (for prompts over 100,000 tokens) | $0.50 / MTok | $0.625 / MTok | $1 / MTok | $0.05 / MTok | $2.50 / MTok |"
skill-check: SKILL table agrees on base input/output (Opus 5.5 $4/$20, Sonnet 5.5 $2/$10, Haiku 5.5 $0.10/$0.50 up to 100K) and on cache reads ($0.20 Opus 5.5, $0.10 Sonnet 5.5). Cache-write columns and Haiku over-100K come from DOCS only. The pricing page gives no rate-effective dates: record 2026-12-14 as the observation date only, not as an effective date. Pricing also varies with Batch, eligible US-only inference, fast mode and server-side tools (https://platform.claude.com/docs/en/about-claude/pricing#model-pricing).

### cl-5 batch discount
claim: The Batch API is 50 percent off input and output: Opus 5.5 $2 / $10, Sonnet 5.5 $1 / $5, Haiku 5.5 $0.05 / $0.25 (up to 100K prompt) and $0.25 / $1.25 (over).
url: https://platform.claude.com/docs/en/about-claude/pricing#batch-processing
version: current page (DOCS)
fetched: 2026-12-14
quote: "The Batch API allows asynchronous processing of large volumes of requests with a 50 percent discount on both input and output tokens."
quote2: "| Claude Opus 5.5 | $2 / MTok | $10 / MTok |"

### cl-6 response model field
claim: The Messages response carries the `model` id string of the model that handled the request (example "claude-opus-5-5"); model ids are dateless pinned snapshots.
url: https://platform.claude.com/docs/en/api/messages
version: current page (DOCS)
fetched: 2026-12-14
quote: "\"model\": \"claude-opus-5-5\","
quote2: "Every Claude model ID is a pinned snapshot, including the dateless IDs used from the 4.6 generation on." (https://platform.claude.com/docs/en/about-claude/models/overview, carried from the data-contract-gate card)
note: Whether the response model can differ from the request model (fallbacks) is a SKILL note (server-side `fallbacks` beta), not verified on a docs page here: unverified.

### cl-7 rate limit response headers
claim: Responses carry anthropic-ratelimit-{requests,tokens,input-tokens,output-tokens}-{limit,remaining,reset} headers; reset values are RFC 3339 times; tokens-* shows the most restrictive limit.
url: https://platform.claude.com/docs/en/api/rate-limits
version: current page (DOCS)
fetched: 2026-12-14
quote: "`anthropic-ratelimit-requests-remaining` | The number of requests remaining before being rate limited."
quote2: "`anthropic-ratelimit-tokens-reset` | The time when the token rate limit is fully replenished, provided in RFC 3339 format."

### cl-8 Python SDK version
claim: The latest `anthropic` Python package on PyPI is 2.20.0 (uploaded 2026-12-10).
url: https://pypi.org/project/anthropic/
version: 2.20.0
fetched: 2026-12-14
quote: "2.20.0" (PyPI JSON API info.version; upload_time 2026-12-10)
note: PyPI is the package registry, not an allow-listed docs domain; the Anthropic docs pages were not searched for a pinned version: unverified there. Pin in requirements and re-check.

### cl-9 SKILL-only facts (not on a fetched docs page)
claim: Opus 5.5 and Sonnet 5.5 reject forced tool_choice any/tool (400); Opus 5.5 cannot disable thinking; Sonnet 5.5 400s on thinking disabled.
url: none (claude-api skill, cached 2026-11-03)
version: SKILL
fetched: 2026-12-14
quote: n/a
note: unverified against docs pages in this run.
