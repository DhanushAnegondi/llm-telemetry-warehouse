create table ref.price (
  price_id bigint generated always as identity primary key,
  provider text not null check (provider in ('openai', 'anthropic')),
  model text not null,
  min_prompt_tokens int not null default 0 check (min_prompt_tokens >= 0),
  valid_from timestamptz not null,
  input_per_mtok numeric(12, 6) not null,
  output_per_mtok numeric(12, 6) not null,
  cache_read_per_mtok numeric(12, 6),
  cache_write_per_mtok numeric(12, 6),
  batch_factor numeric(4, 3) check (batch_factor > 0 and batch_factor <= 1),
  drill boolean not null default false,
  source_card text not null,
  source_url text not null,
  observed_on date not null,
  recorded_at timestamptz not null default now()
);

create function ref.model_prices(include_drill boolean)
returns table (
  price_id bigint, provider text, model text, min_prompt_tokens int, valid tstzrange,
  input_per_mtok numeric, output_per_mtok numeric, cache_read_per_mtok numeric,
  cache_write_per_mtok numeric, batch_factor numeric, drill boolean
)
language sql stable
as $$
  with newest as (
    select distinct on (provider, model, min_prompt_tokens, valid_from)
      price_id, provider, model, min_prompt_tokens, valid_from, input_per_mtok,
      output_per_mtok, cache_read_per_mtok, cache_write_per_mtok, batch_factor, drill
    from ref.price
    where include_drill or not drill
    order by provider, model, min_prompt_tokens, valid_from, price_id desc
  )
  select
    price_id, provider, model, min_prompt_tokens,
    tstzrange(valid_from, lead(valid_from) over (
      partition by provider, model, min_prompt_tokens order by valid_from
    )),
    input_per_mtok, output_per_mtok, cache_read_per_mtok, cache_write_per_mtok,
    batch_factor, drill
  from newest
$$;

create view ref.model_price as
select
  price_id, provider, model, min_prompt_tokens, valid, input_per_mtok, output_per_mtok,
  cache_read_per_mtok, cache_write_per_mtok, batch_factor
from ref.model_prices(false);

grant select, insert on ref.price to ltw_app;
grant select on ref.price, ref.model_price to ltw_reader;
grant select on ref.model_price to ltw_app;
grant execute on function ref.model_prices(boolean) to ltw_app, ltw_reader;
