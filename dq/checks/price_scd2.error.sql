with ranges as (
    select
        p.provider,
        p.model,
        p.min_prompt_tokens,
        lower(p.valid) as valid_from,
        upper(p.valid) as valid_to,
        lag(upper(p.valid)) over w as previous_to,
        lead(lower(p.valid)) over w as next_from
    from ref.model_prices(false) as p
    window w as (
        partition by p.provider, p.model, p.min_prompt_tokens
        order by lower(p.valid), p.price_id
    )
),
no_zero_tier as (
    select provider, model
    from ref.model_prices(false)
    group by provider, model
    having min(min_prompt_tokens) > 0
)
select 'price_gap' as rule_id, provider, model, min_prompt_tokens, valid_from
from ranges
where previous_to < valid_from
union all
select 'price_overlap', provider, model, min_prompt_tokens, valid_from
from ranges
where previous_to > valid_from
union all
select 'open_range_before_newer', provider, model, min_prompt_tokens, valid_from
from ranges
where valid_to is null and next_from is not null
union all
select 'tier_zero_missing', provider, model, null, null
from no_zero_tier
order by rule_id, provider, model, min_prompt_tokens
