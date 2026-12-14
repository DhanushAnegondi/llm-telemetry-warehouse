# Source cards: OpenAI historical prices, tokenizers, chat token counting for WildChat-1M models (M0.2b)
Fetched 2026-12-14. Pages: openai.com/index/* announcement posts and web.archive.org snapshots of openai.com/pricing, github.com/openai/tiktoken and openai-cookbook. All prices USD per 1K tokens (input / output). The posts show no machine-readable publish date in the fetched text except where stated; dates below come from the post text ("Today", "June 13th") plus the URL titles, and are marked unverified where inferred.

### oa-1 gpt-3.5-turbo / gpt-3.5-turbo-0301 launch price
claim: gpt-3.5-turbo (initially the 0301 snapshot) was $0.002 per 1K tokens, input and output alike; 0301 was to be supported "through at least June 1st", with the gpt-3.5-turbo alias moving to a new stable release later.
url: https://openai.com/index/introducing-chatgpt-and-whisper-apis/
version: post, March 2023 (date not in fetched text: unverified; Wayback snapshot below fixes it by 2023-03-02)
fetched: 2026-12-14
quote: "It is priced at $0.002 per 1k tokens, which is 10x cheaper than our existing GPT-3.5 models."
quote2: "gpt-3.5-turbo-0301 / which will be supported through at least June 1st, and we'll update / gpt-3.5-turbo / to a new stable release in April."
archive: http://web.archive.org/web/20230302000738/https://openai.com/pricing (snapshot 2023-03-02) lines "gpt-3.5-turbo" / "$0.002 / 1K tokens"

### oa-2 GPT-4 launch price, gpt-4-0314
claim: gpt-4 (8K context) $0.03 per 1K prompt tokens, $0.06 per 1K completion tokens; gpt-4-0314 pinned and supported until June 14 (2023); gpt-4-32k $0.06 / $0.12.
url: https://openai.com/index/gpt-4-research/
version: post, March 14 2023 (date: unverified in fetched text)
fetched: 2026-12-14
quote: "Pricing is $0.03 per 1k prompt tokens and $0.06 per 1k completion tokens."
quote2: "you can pin the current version by calling gpt-4-0314, which we'll support until June 14"

### oa-3 June 13 2023: gpt-3.5-turbo-0613, gpt-4-0613, input price cut, alias upgrade date
claim: On 2023-06-13 gpt-3.5-turbo input fell 25% to $0.0015 (output $0.002); gpt-3.5-turbo-16k $0.003 / $0.004; gpt-3.5-turbo and gpt-4 aliases were auto-upgraded to the -0613 snapshots on June 27 (2023). The price paragraph names the gpt-3.5-turbo alias, which still resolved to 0301 until the Jun 27 upgrade. Billing of explicitly pinned gpt-3.5-turbo-0301 requests between Jun 13 and Jun 27: unverified (the announcement gives no snapshot-specific billing rule).
url: https://openai.com/index/function-calling-and-other-api-updates/
version: post dated June 13, 2023 (page text)
fetched: 2026-12-14
quote: "Today we're reducing the cost of / gpt-3.5-turbo / 's input tokens by 25%. Developers can now use this model for just $0.0015 per 1K input tokens and $0.002 per 1K output tokens"
quote2: "will automatically be upgraded to the new models listed above on June 27th."
note: gpt-4-0613 price unchanged by this post (no gpt-4 price line); confirmed by the Wayback snapshot in oa-4. That the cut applied to explicitly pinned 0301 requests: unverified (docs do not say).

### oa-4 Wayback snapshot, 2023-09-16
claim: In Sept 2023 the pricing page showed GPT-4 8K at $0.03 (input) / $0.06 (output) and GPT-3.5 Turbo 4K at $0.0015 / $0.002. So gpt-4-0613 = $0.03 / $0.06.
url: http://web.archive.org/web/20230916090817/https://openai.com/pricing
version: snapshot 2023-09-16
fetched: 2026-12-14
quote: "GPT-4" / "8K context" / "$0.03" / "$0.06" / "4K context" / "$0.0015" / "$0.002"
note: Quote is the sequence of text nodes from the stripped page (tags removed), joined by " / ". Column labels (Input/Output) not re-read: unverified, order matches the known layout.

### oa-5 Nov 6 2023: gpt-3.5-turbo-1106, gpt-4-1106-preview
claim: gpt-4-1106-preview $0.01 input / $0.03 output; gpt-3.5-turbo-1106 $0.001 input / $0.002 output. OpenAI first said the gpt-3.5-turbo alias would move to 1106 on December 11, then retracted it: the alias did not move then.
url: https://openai.com/index/new-models-and-developer-products-announced-at-devday/
version: post November 6, 2023 (page text)
fetched: 2026-12-14
quote: "GPT-4 Turbo input tokens are 3x cheaper than GPT-4 at $0.01 and output tokens are 2x cheaper at $0.03."
quote2: "GPT-3.5 Turbo input tokens are 3x cheaper than the previous 16K model at $0.001 and output tokens are 2x cheaper at $0.002."
quote3: "We have edited the blogpost to remove this line since this will no longer be happening."
note: "Older models will continue to be accessible by passing gpt-3.5-turbo-0613 in the API until June 13, 2024." (same page). Effective date of the 1106 price = Nov 6 for the new models only: "Those lower prices only apply to the new GPT-3.5 Turbo introduced today."

### oa-6 Jan 25 2024: gpt-3.5-turbo-0125, gpt-4-0125-preview, alias upgrade
claim: gpt-3.5-turbo-0125 input $0.0005 / output $0.0015 (input -50%, output -25%); the post says the unpinned gpt-3.5-turbo alias would be upgraded from 0613 to 0125 two weeks after 0125 launches (a planned schedule; the date the upgrade actually executed is unverified). gpt-4-0125-preview $0.01 / $0.03.
url: https://openai.com/index/new-embedding-models-and-api-updates/
version: post January 25, 2024 (page text)
fetched: 2026-12-14
quote: "Input prices for the new model are reduced by 50% to $0.0005 /1K tokens and output prices are reduced by 25% to $0.0015 /1K tokens."
quote2: "Customers using the unpinned / gpt-3.5-turbo / model alias will be automatically upgraded from / gpt-3.5-turbo-0613 / to / gpt-3.5-turbo-0125 / two weeks after this model launches."
archive: http://web.archive.org/web/20240216010132/https://openai.com/pricing (snapshot 2024-02-16): "gpt-4-0125-preview" / "$0.01" / "$0.03" and "gpt-4-1106-preview" / "$0.01" / "$0.03"
note: So the alias gpt-3.5-turbo was 0301 until Jun 27 2023, 0613 until the 0125 upgrade (about Feb 2024), then 0125 (planned schedule only; executed cutover date unverified). The Jun 13 2023 input cut was announced for the alias while it still pointed to 0301; pinned-0301 billing is unverified.

### oa-7 tokenizer per model
claim: tiktoken maps gpt-4-* (incl. gpt-4-0314, gpt-4-32k) and gpt-3.5-turbo-* (0301, 0613, 1106, 0125) to cl100k_base; gpt-4-1106-preview and gpt-4-0125-preview match the `gpt-4-` prefix.
url: https://github.com/openai/tiktoken/blob/main/tiktoken/model.py
version: main branch
fetched: 2026-12-14
quote: "\"gpt-4-\": \"cl100k_base\",  # e.g., gpt-4-0314, etc., plus gpt-4-32k"
quote2: "\"gpt-3.5-turbo-\": \"cl100k_base\",  # e.g, gpt-3.5-turbo-0301, -0401, etc."
note: Prefix match for the 1106/0125 preview names is inference from the prefix table; no line names them: unverified.

### oa-8 counting chat-message tokens
claim: For gpt-3.5-turbo-0125, gpt-4-0314, gpt-4-0613 the cookbook counts: per message add 3, plus the encoded token count of every field value in the message (role, content, name and any other field), plus 1 more for each `name` field; add 3 once per request to prime the reply. The role/content-only formula sum(3 + tokens(role) + tokens(content)) + 3 holds only for messages with exactly those two fields. It is an estimate for the listed models.
url: https://github.com/openai/openai-cookbook/blob/main/examples/How_to_count_tokens_with_tiktoken.ipynb
version: main branch
fetched: 2026-12-14
quote: "tokens_per_message = 3" / "tokens_per_name = 1"
quote2: "num_tokens += 3  # every reply is primed with <|start|>assistant<|message|>"
note: In the current notebook gpt-3.5-turbo-0301 and 1106 use a generic gpt-3.5-turbo fallback that resolves to 0125 counting (not their own per-model rule), so treat counts for 0301 and 1106 as estimates. gpt-4-1106-preview and gpt-4-0125-preview fall into the generic "gpt-4" branch, which the notebook maps to gpt-4-0613 counting.

### oa-9 summary of prices (USD per 1K, input / output) with effective date
gpt-3.5-turbo-0301: 0.002 / 0.002 from launch (oa-1); 0.0015 / 0.002 from 2023-06-13 applies to the gpt-3.5-turbo alias (oa-3); for pinned 0301: unverified.
gpt-3.5-turbo-0613: 0.0015 / 0.002 from 2023-06-13 (oa-3, oa-4).
gpt-3.5-turbo-1106: 0.001 / 0.002 from 2023-11-06 (oa-5).
gpt-3.5-turbo-0125: 0.0005 / 0.0015 at launch (oa-6); launch day and alias cutover day: unverified here.
gpt-4-0314, gpt-4-0613 (8K): 0.03 / 0.06 (oa-2, oa-4).
gpt-4-1106-preview: 0.01 / 0.03 from 2023-11-06 (oa-5).
gpt-4-0125-preview: 0.01 / 0.03 (oa-6 archive); launch date 2024-01-25 per the post "Today, we are releasing"; the post states no rate for it. The $0.01 / $0.03 rate is documented by 2024-02-16 (Wayback snapshot); that this rate applied from exactly 2024-01-25: unverified.
unverified: whether OpenAI applied the Jun 13 2023 input cut to the pinned 0301 snapshot; the date the alias actually moved to 0125 (only the planned two-week schedule is documented); exact-day effectiveness of the 0125-preview rate.
