select
  price_id, provider, model, min_prompt_tokens, lower(valid), upper(valid), input_per_mtok,
  output_per_mtok, cache_read_per_mtok, cache_write_per_mtok
from ref.model_prices(false)
order by price_id
