# Source cards: WildChat-1M and HelpSteer2 (M0.2b)
Fetched 2026-12-14. Dataset cards = raw README.md of the Hugging Face dataset repos (huggingface.co/datasets/<id>/raw/main/README.md). Papers via arxiv.org. Quotes checked against the fetched text.

### ds-1 WildChat-1M license
claim: allenai/WildChat-1M is ODC-BY (changed from AI2 ImpACT in June 2024, retroactively).
url: https://huggingface.co/datasets/allenai/WildChat-1M
version: README as of fetch (last card update line: 2026-12-03)
fetched: 2026-12-14
quote: "WildChat is now made available under the [**ODC-BY License**](https://opendatacommons.org/licenses/by/1-0/)."
quote2: "This change is retroactively applied to any previous downloads under the ImpACT license."
note: The paper abstract (arXiv 2405.01470) still says "AI2 ImpACT Licenses"; the card supersedes it. ODC-BY attribution terms were not fetched (opendatacommons.org not on the allowlist): unverified. The card sets no further redistribution terms; a separate WildChat-1M-Full (toxic included) is gated "approval and justification".

### ds-2 WildChat-1M fields and flags
claim: Conversation-level fields: conversation_hash, model, timestamp (last turn, UTC), conversation (list of turns with role, content, language, toxic, redacted, hashed_ip ...), turn, language, openai_moderation, detoxify_moderation, toxic, redacted, state, country, hashed_ip, header. `redacted` = PII detected and anonymized; `toxic` = flagged by OpenAI Moderation or Detoxify.
url: https://huggingface.co/datasets/allenai/WildChat-1M#data-fields
version: README as of fetch
fetched: 2026-12-14
quote: "`redacted` (bool): Whether this conversation contains any utterances in which PII is detected and anonymized."
quote2: "`toxic` (bool): Whether this conversation contains any utterances considered to be toxic by either OpenAI Moderation or Detoxify."
quote3: "`timestamp` (timestamp): The timestamp of the last turn in the conversation in UTC."
note: `model` is documented only as "The underlying OpenAI model, such as gpt-3.5-turbo or gpt-4." The card does not list the dated snapshots (gpt-3.5-turbo-0301 ...): unverified. conversation_hash is not unique.

### ds-3 WildChat-1M PII handling and toxic content
claim: PII was de-identified with Microsoft Presidio plus hand-written rules; toxic conversations were removed from this version (2024-07-22); conversations flagged for PII by an external study were removed (2024-10-17); two conversations with exposed credentials removed (2026-12-03). So toxic is expected false in this version (inference).
url: https://huggingface.co/datasets/allenai/WildChat-1M#updates
version: README as of fetch
fetched: 2026-12-14
quote: "The data has been de-identified with Microsoft Presidio and hand-written rules by the authors."
quote2: "All toxic conversations identified by the OpenAI Moderations API or Detoxify have been removed from this version of the dataset."
quote3: "Note that this version of the dataset only contains non-toxic user inputs/ChatGPT responses."

### ds-4 WildChat time range and size
claim: Collection ran 2023-04-09 00:00 to 2024-05-01 00:00 (time zone not stated); the paper describes 1M conversations, over 2.5M turns, collected with opt-in consent; 25.53% of conversations come from the GPT-4 chatbot, the rest GPT-3.5; 68 languages.
url: https://arxiv.org/abs/2405.01470 (html: https://arxiv.org/html/2405.01470)
version: arXiv 2405.01470 (ICLR 2024)
fetched: 2026-12-14
quote: "The current dataset compilation spanned from April 9, 2023, at 12 AM to May 1, 2024, at 12 AM."
quote2: "In this version, 25.53% of the conversations come from the GPT-4 chatbot, while the rest come from the GPT-3.5 chatbot." (dataset card)
note: The HF card states no date range; the range is from the paper, whose "current" compilation may predate later card edits: the 1M subset's actual min/max timestamp is unverified until computed from data.

### ds-5 HelpSteer2 license, fields, scale
claim: nvidia/HelpSteer2 is CC-BY-4.0; each row has a prompt, a response and five attributes (helpfulness, correctness, coherence, complexity, verbosity), each an integer 0-4. Treat the five as separate axes, not one "higher is better" scale: higher complexity means greater intellectual depth of the prompt/response, and higher verbosity means more detail (including responses that are too verbose). Source: label definitions at https://huggingface.co/datasets/nvidia/HelpSteer2 and annotation rubric at https://arxiv.org/html/2406.08673.
url: https://huggingface.co/datasets/nvidia/HelpSteer2
version: README as of fetch; paper arXiv 2406.08673
fetched: 2026-12-14
quote: "HelpSteer2 is an open-source Helpfulness Dataset (CC-BY-4.0)"
quote2: "Annotators rated each response on a Likert 5 scale (between 0 and 4) for each attribute (helpfulness, correctness, coherence, complexity and verbosity)."
quote3: "**Helpfulness**: Overall helpfulness of the response to the prompt."
note: The README's separate HelpSteer (v1) paragraph says "each ranging between 0 and 4 where higher means better"; the 0-4 statement for HelpSteer2 is quote2. Exact column names for prompt/response: not re-read from the file schema, unverified.

### ds-6 HelpSteer2 label collection
claim: About 1000 US-based contractors via Scale AI; each sample annotated by 3 to 5 annotators (5 only if the first three disagreed by more than 2 points on helpfulness); final labels = mean of the three annotators who agree most, rounded; mean 3.41 annotators per sample; individual annotations are released in the `disagreements` subset.
url: https://huggingface.co/datasets/nvidia/HelpSteer2#annotation-methodology-short
version: README as of fetch
fetched: 2026-12-14
quote: "Every sample was independently annotated by a minimum of three annotators and up to five annotators, if the initial annotators do not agree with each other sufficiently (2 points or less on helpfulness)."
quote2: "The final annotations (mean of 3.41 annotators) were obtain by taking the mean of the three annotators who agree with each other most, rounded to the nearest integer."
note: The card's wording "(2 points or less on helpfulness)" is ambiguous (agreement vs disagreement); quoted as written.

### ds-7 HelpSteer2 split sizes
claim: train 20,324 rows (95%), validation 1,038 rows (5%); total 21,362 prompt-response rows.
url: https://huggingface.co/datasets/nvidia/HelpSteer2#using-the-huggingface-datasets-library
version: README as of fetch
fetched: 2026-12-14
quote: "train = ds['train'] # len(train) = 20324 (95%)" / "val = ds['validation']     # len(val) = 1038 (5%)"
quote2: "As a result, many annotations were filtered away to retain only 20, 324 samples."
note: "20, 324" in quote2 is the card's own spacing; this count is the train figure. The 21,362 total is the sum, and is also printed in the card's HelpSteer v1 paragraph, so confirm before quoting a total.

### ds-8 papers
claim: WildChat paper: arXiv 2405.01470 (Zhao, Ren, Hessel, Cardie, Choi, Deng; ICLR 2024). HelpSteer2 paper: arXiv 2406.08673; HelpSteer2-Preference: arXiv 2410.01257 (the card's own link).
url: https://arxiv.org/abs/2406.08673
version: arXiv
fetched: 2026-12-14
quote: "we release HelpSteer2, a permissively licensed preference dataset (CC-BY-4.0)."
