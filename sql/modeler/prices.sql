select
  price_id, provider, model, min_prompt_tokens, lower(valid), upper(valid), input_per_mtok,
  output_per_mtok, cache_read_per_mtok, cache_write_per_mtok, drill
from ref.model_prices(%(include_drill)s)
