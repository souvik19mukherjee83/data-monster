.PHONY: up down logs build test lint fmt check demo-seed demo-simulate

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

demo-seed:
	uv run datamonster-demo-seed

demo-simulate:
	uv run datamonster-demo-simulate
