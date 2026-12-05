# Contributing to Data Monster

Thanks for helping tame the monster. This project is early, so small, focused contributions are especially useful.

## Development setup

### Option A: Docker Compose (recommended)

Prerequisites: Docker Desktop with the WSL2 backend, Git.

```bash
cp .env.example .env
docker compose up --build
```

The API is available at <http://localhost:8000/docs>.

### Option B: Local Python

Prerequisites: Python 3.12, [uv](https://docs.astral.sh/uv/), and a running PostgreSQL + Redis if you need them.

```bash
uv sync --all-extras
uv run pytest
uv run ruff check .
```

### Pre-commit hooks

```bash
uv run pre-commit install
```

## Code style

- Python 3.12, type hints on public functions.
- `ruff` for linting and formatting.
- Keep modules small and explicit; prefer composition over inheritance.
- Never commit secrets, real customer data, database dumps, or large generated artifacts.

## Commit sign-off

This project uses the Developer Certificate of Origin (DCO). Sign every commit:

```bash
git commit -s -m "feat: add PostgreSQL adapter"
```

## Pull requests

- Keep changes focused; one logical change per PR.
- Add or update tests.
- Update documentation when behavior changes.
- Make sure `uv run ruff check .` and `uv run pytest` pass.
- Describe the problem, the change, and any trade-offs.

## Reporting security issues

Do not open a public issue. See [SECURITY.md](SECURITY.md).
