.PHONY: up down logs build test lint fmt check

up:
	docker compose up --build

down:
	docker compose down

logs:
	docker compose logs -f

build:
	docker compose build

test:
	uv run pytest

lint:
	uv run ruff check .

fmt:
	uv run ruff format .

check: lint test
