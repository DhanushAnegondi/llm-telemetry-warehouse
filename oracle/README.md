# Independent Invoice Oracle (M3.2)

Recomputes February 2024 OpenAI spend directly from raw WildChat-1M Parquet shards under `data/raw/wildchat/` with no pipeline imports (stdlib + `pyarrow` + `tiktoken` only).

- **Call window:** Assistant turns whose own message `timestamp` is in `[2024-02-01, 2024-03-01)` UTC. Streams one shard and one row group at a time using nested `conversation.list.element.timestamp` stats; non-pinned models are counted separately.
- **Tokens:** `tiktoken` `cl100k_base` (`oa-7`, `disallowed_special=()`) using the OpenAI cookbook chat rule (`oa-8`): `sum(3 + tokens(role) + tokens(content)) + 3` over all messages preceding the assistant turn; `output_tokens = tokens(assistant content)`; `cached_input_tokens = 0`. WildChat messages carry no `name` field and no system prompt.
- **Prices (USD per 1K tokens, `Decimal`):** `gpt-4-1106-preview` `0.01 / 0.03` (`oa-5`), `gpt-3.5-turbo-0613` `0.0015 / 0.002` (`oa-3`), `gpt-3.5-turbo-0125` `0.0005 / 0.0015` (`oa-6`).
- **Unverified in source cards:** `gpt-4-1106-preview` -> `cl100k_base` is inferred from the `gpt-4-` prefix (`oa-7`); the cookbook formula is an estimate and does not explicitly name `gpt-3.5-turbo-0613` (`oa-8`); exact `gpt-3.5-turbo-0125` launch and alias-cutover dates (`oa-6`, `oa-9`); absence of hidden system prompts, zero cached tokens, and parity with any real OpenAI bill (WildChat stores no usage or invoice).
- **Run:** `.venv/bin/python oracle/invoice.py` (writes `data/invoice/openai-2024-02.csv`; supports `--start`, `--end`, `--out`, `--no-write`).
