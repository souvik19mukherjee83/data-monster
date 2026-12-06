# Data Monster

> **Tame your data monster.**

Data Monster is an open-source platform for connecting to messy, live data sources — SQL databases, Excel workbooks, CSV/Parquet files, and APIs — then profiling, cleaning, understanding, and querying them with grounded, cited LLM answers.

**Status:** early alpha. The first vertical slice (connect → profile → plan → clean → ledger) runs against PostgreSQL and Excel/CSV/Parquet.

## Why Data Monster

Most “chat with your data” tools assume clean schemas, tidy column names, and a single database. Real data is not like that. Data Monster is built around three principles:

1. **Raw data is immutable.** Cleaning happens in a versioned curated layer, never by overwriting the source.
2. **The LLM is a translator, not the source of truth.** Every number in an answer must trace back to an executed query.
3. **Risky changes require human approval.** Types, joins, metrics, and destructive cleaning actions are reviewed.

## What it does

- Connects to SQL databases, Excel/CSV/Parquet files, and (later) REST APIs.
- Profiles schemas and data: nulls, types, duplicates, outliers, PII, relationships.
- Detects semantic meaning: emails, currencies, dates, identifiers, entities, joins.
- Proposes and applies auditable cleaning pipelines.
- Builds a versioned semantic catalog of tables, columns, glossary terms, and metrics.
- Answers natural-language questions with validated SQL, result verification, and citations.
- Continuously checks live sources for schema changes, drift, and freshness.

## Architecture

```
User / API / UI
      │
      ▼
Orchestrator: intent → retrieval → plan → query → verify
      │
      ├── Semantic catalog (PostgreSQL + pgvector)
      ├── Query engine (SQLGlot guard + read-only execution)
      ├── Cleaner (Polars/DuckDB, versioned pipelines)
      ├── Checker (freshness, schema drift, data drift)
      └── LLM gateway (LiteLLM + Instructor)
      │
      ▼
Connectors: PostgreSQL · MySQL · SQLite · Excel · CSV · Parquet · JSON
```

## Quickstart

Prerequisites: Docker Desktop (WSL2 backend), Git, and optionally [uv](https://docs.astral.sh/uv/).

```bash
cp .env.example .env
docker compose up --build
```

On Windows PowerShell:

```powershell
Copy-Item .env.example .env
docker compose up --build
```

Then:

```bash
curl http://localhost:8000/health/live
curl http://localhost:8000/health/ready
```

- API docs: <http://localhost:8000/docs>
- Caddy entry point: <http://localhost>
- Object storage console: <http://localhost:9001>
- Metadata database: `localhost:55432` (user/password/database `datamonster`)

### Run the first vertical slice over HTTP

```bash
# 1. Register and probe a source
curl -X POST http://localhost:8000/sources \
  -H 'content-type: application/json' \
  -d '{"name":"Commerce demo","location":"postgresql+psycopg://datamonster:datamonster@localhost:55432/datamonster","schema":"commerce"}'

# 2. Profile a table (read-only)
curl 'http://localhost:8000/sources/<id>/tables/customers/profile?limit=10000'

# 3. Ask for a deterministic cleaning plan
curl -X POST 'http://localhost:8000/sources/<id>/tables/customers/plan'

# 4. Apply it, approving the medium/high-risk actions you accept
curl -X POST 'http://localhost:8000/sources/<id>/tables/customers/runs' \
  -H 'content-type: application/json' \
  -d '{"approved":["<action-id>"],"actor":"you"}'

# 5. Inspect the ledger and the curated snapshot
curl 'http://localhost:8000/runs?source_id=<id>'
curl 'http://localhost:8000/runs/<run-id>/rows?layer=curated&limit=20'

# 6. Catalog the curated snapshot (semantic types, primary key, evidence)
curl -X POST 'http://localhost:8000/runs/<run-id>/catalog'
curl 'http://localhost:8000/catalog?source_id=<id>'

# 7. Query curated snapshots through the guard (read-only, cited)
curl 'http://localhost:8000/sources/<id>/query/tables'
curl -X POST 'http://localhost:8000/sources/<id>/query' \
  -H 'content-type: application/json' \
  -d '{"sql":"SELECT country, count(*) AS n FROM customers GROUP BY 1 ORDER BY n DESC","max_rows":20}'
```

Queries run inside an isolated DuckDB session with external access disabled.
The source database is never contacted, and every result names the curated
snapshot keys it read.

Sources are read-only. Every run writes an immutable raw snapshot, a curated
snapshot, and a ledger entry that names both; credentials are masked in every
response.

### Load the demo dataset

The repository ships a deterministic, deliberately messy commerce dataset for
development and tests:

```bash
uv sync --all-extras
uv run datamonster-demo-seed      # creates schema `commerce` and loads it
uv run datamonster-demo-simulate  # optional: generate live changes every 5s
```

The simulator inserts events, updates orders without touching timestamps,
bumps watermark columns, and deletes rows, so every monitoring tier has
something to detect. See [`fixtures/demo/README.md`](fixtures/demo/README.md).

## Local development

```bash
uv sync --all-extras
uv run pytest
uv run ruff check .
```

Or use the container stack:

```bash
docker compose up --build
```

## Project layout

```
src/data_monster/     Python package
  api/                FastAPI application
  core/               configuration, logging, security
  connectors/         source adapters
  profiling/          schema and data profiling
  cleaning/           issue detection and cleaning pipelines
  semantics/          semantic types, relationships, glossary
  catalog/            metadata models and repository
  query/              planner, compiler, SQL guard, verifier
  checker/            freshness, schema, and drift checks
  llm/                LiteLLM + Instructor gateway
web/                  UI (planned)
infra/                Docker, Caddy, LiteLLM, deployment
docs/                 architecture, ADRs, roadmap
tests/                unit and integration tests
fixtures/             synthetic demo data only
```

## Roadmap

- [x] PostgreSQL + Excel/CSV/Parquet adapters
- [x] Profiling and issue detection
- [x] Cleaning ledger and curated snapshots
- [x] Source, profile, plan, apply, and ledger HTTP API
- [x] Semantic typing and versioned catalog
- [ ] Glossary terms and metric definitions
- [x] Guarded read-only query over curated snapshots
- [ ] Guarded natural-language querying
- [ ] Continuous checker for live sources
- [ ] Docker Compose and cloud deployment
- [ ] Additional adapters (MySQL, SQL Server, Snowflake, BigQuery, APIs)

See [`docs/roadmap.md`](docs/roadmap.md) for details.

## Contributing

Contributions are welcome. Please read [`CONTRIBUTING.md`](CONTRIBUTING.md) and sign off your commits with `git commit -s`.

## License

Apache-2.0. See [`LICENSE`](LICENSE).
