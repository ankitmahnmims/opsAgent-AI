.PHONY: up down build migrate logs shell test fresh ps

up:
	docker compose up -d

down:
	docker compose down

build:
	docker compose build --no-cache

migrate:
	docker compose run --rm --no-deps app alembic upgrade head

logs:
	docker compose logs -f app

ps:
	docker compose ps

shell:
	docker compose exec app bash

test:
	docker compose exec app pytest tests/ -v

fresh:
	docker compose down -v
	docker compose up -d --build
	@echo "Waiting for services to be healthy..."
	@sleep 8
	$(MAKE) migrate
