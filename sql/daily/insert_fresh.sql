insert into daily_fresh (
  day, source, feature, tenant, prompt_version, model, traces, calls, input_tokens,
  output_tokens, cache_read_tokens, cache_write_tokens, cost_usd, unpriced_calls, max_file_id,
  price_hash
)
values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
