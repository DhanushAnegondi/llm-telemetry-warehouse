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

dq:
	DQ_CHECKS_DIR=dq/checks uv run python -m dqkit

.PHONY: dq
