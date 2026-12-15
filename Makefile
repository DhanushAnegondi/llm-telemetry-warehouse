COMPOSE := docker compose
LTW_DATA_DIR ?= $(CURDIR)/data
export LTW_DATA_DIR

up:
	$(COMPOSE) up -d --wait --build
	curl -fsS --retry 10 --retry-connrefused --retry-delay 1 http://127.0.0.1:13133/

down:
	$(COMPOSE) down

ps:
	$(COMPOSE) ps -a

logs:
	$(COMPOSE) --profile pipeline logs -f --tail=100

run:
	mkdir -p $(LTW_DATA_DIR)/lake $(LTW_DATA_DIR)/payloads
	$(COMPOSE) --profile pipeline up -d --wait --build lander modeler

replay:
	test -n "$(DAY)"
	OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:4318 uv run python -m traffic $(REPLAY_ARGS)

migrate:
	bash docker/migrate.sh

check:
	uv run ruff check .
	uv run ruff format --check .
	uv run pytest tests/unit -q

.PHONY: up down ps logs run replay migrate check ci status hooks

REPLAY_ARGS = --month $(shell echo $(DAY) | cut -c1-7) --day $(DAY) --root $(RAW) --run r-$(DAY)
RAW ?= $(LTW_DATA_DIR)/raw

drill-price:
	uv run python -m scripts.drill_price

data:
	uv run python scripts/fetch_data.py $(RAW)

.PHONY: data

prices:
	uv run python scripts/load_prices.py

labels:
	uv run python scripts/build_labels.py $(RAW)/helpsteer2/validation.jsonl.gz data/labels/hs2-val-300-s1.jsonl

.PHONY: prices labels drill-price

dq:
	DQ_CHECKS_DIR=dq/checks uv run python -m dqkit

.PHONY: dq

LTW_LAKE ?= $(LTW_DATA_DIR)/lake

daily:
	@test -n "$(DAY)" -a -n "$(SOURCE)" || { echo "usage: make daily DAY=YYYY-MM-DD SOURCE=traffic"; exit 2; }
	inputs=$$(LTW_LAKE=$(LTW_LAKE) uv run python -m telemetry daily-inputs --day $(DAY) --source $(SOURCE)) \
	&& $(COMPOSE) --profile spark run --rm --build spark --inputs /data/lake/$${inputs#$(LTW_LAKE)/} \
	&& run=$$(basename $$inputs .json) \
	&& LTW_LAKE=$(LTW_LAKE) uv run python -m telemetry load-daily --day $(DAY) --source $(SOURCE) --run $${run#inputs-}

.PHONY: daily

ci:
	uv run python scripts/ci.py

status:
	uv run python scripts/post_status.py

hooks:
	git config core.hooksPath .githooks

drill:
	@test -n "$(NAME)" || { echo "usage: make drill NAME=dup_export [ARGS='--day 2024-02-17']"; exit 2; }
	uv run python -m scripts.drills $(NAME) $(ARGS)

.PHONY: drill
