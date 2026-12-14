COMPOSE := docker compose

up:
	$(COMPOSE) up -d --wait --build
	curl -fsS --retry 10 --retry-connrefused --retry-delay 1 http://127.0.0.1:13133/

down:
	$(COMPOSE) down

ps:
	$(COMPOSE) ps -a

logs:
	$(COMPOSE) logs -f --tail=100

migrate:
	bash docker/migrate.sh

check:
	uv run ruff check .
	uv run ruff format --check .
	uv run pytest tests/unit -q

.PHONY: up down ps logs migrate check

RAW ?= data/raw

drill-price:
	uv run python -m scripts.drill_price

prices:
	uv run python scripts/load_prices.py

labels:
	uv run python scripts/build_labels.py $(RAW)/helpsteer2/validation.jsonl.gz data/labels/hs2-val-300-s1.jsonl

.PHONY: prices labels drill-price

LTW_LAKE ?= data/lake

daily:
	@test -n "$(DAY)" -a -n "$(SOURCE)" || { echo "usage: make daily DAY=YYYY-MM-DD SOURCE=traffic"; exit 2; }
	inputs=$$(LTW_LAKE=$(LTW_LAKE) uv run python -m telemetry daily-inputs --day $(DAY) --source $(SOURCE)) \
	&& $(COMPOSE) --profile spark run --rm spark --inputs /data/lake/$${inputs#$(LTW_LAKE)/} \
	&& run=$$(basename $$inputs .json) \
	&& LTW_LAKE=$(LTW_LAKE) uv run python -m telemetry load-daily --day $(DAY) --source $(SOURCE) --run $${run#inputs-}

.PHONY: daily
