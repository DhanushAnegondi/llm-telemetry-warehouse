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
