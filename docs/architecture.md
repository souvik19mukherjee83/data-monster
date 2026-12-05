# Architecture

Data Monster is a semantic data preparation and question-answering platform. It is designed for messy, live, user-connected sources rather than a single curated warehouse.

## Principles

1. **Raw data is immutable.** Every source snapshot is hash-addressed and kept read-only.
2. **Cleaning is versioned.** The curated layer is derived from a pipeline configuration, with a ledger of every action.
3. **The LLM is an untrusted compiler.** It proposes plans, actions, and SQL; deterministic code validates and executes.
4. **Every number has provenance.** Final answers are assembled from executed query results and catalog IDs.
5. **Capability-adaptive monitoring.** The checker probes each source and uses the best strategy available, reporting its fidelity.

## Layers

```
Sources
  PostgreSQL, MySQL, SQLite, Excel, CSV, Parquet, JSON, APIs
        │
        ▼
Adapters + capability probe
        │
        ▼
Raw snapshots (immutable, hash-addressed)
        │
        ▼
Profiling → issue register → cleaning proposals → human review
        │
        ▼
Curated snapshots (versioned) → validation
        │
        ▼
Semantic catalog (tables, columns, types, joins, glossary, metrics)
        │
        ▼
Retrieval → planner → SQL compiler → SQLGlot guard → read-only execution
        │
        ▼
Verification → evidence bundle → cited answer
```

## Services (containerised)

| Service | Role |
|---|---|
| `api` | FastAPI control plane and orchestration |
| `worker` | Ingestion, profiling, cleaning, classification, embedding |
| `scheduler` | Checker loop and periodic jobs |
| `llm-gateway` | LiteLLM proxy for provider routing and budgets |
| `web` | UI (planned) |
| `postgres` | Metadata, catalog, ledger, pgvector |
| `redis` | Queue, cache, locks |
| `object-store` | S3-compatible storage for raw files, snapshots, and artifacts |

`api`, `worker`, and `scheduler` share one image and differ by command. They scale independently.

## Anti-hallucination controls

- Closed vocabulary: the LLM may only reference catalog IDs.
- Structured output: Pydantic schemas via Instructor.
- SQL validation: single statement, SELECT/CTE only, table allowlist, row cap.
- Read-only execution with statement timeout.
- Result verification against baselines and expected shape.
- Numeric grounding: every number in prose must appear in the result bundle.
- Refusal when confidence or freshness is insufficient.
- Human approval for types, joins, metrics, and risky cleaning.

## Storage

- PostgreSQL stores metadata, semantic catalog, cleaning ledger, and embeddings.
- Object storage stores raw uploads and Parquet snapshots.
- The target database is never written to by default.

## Decisions to record as ADRs

- Why PostgreSQL + pgvector for the catalog.
- Why DuckDB + Parquet for file sources.
- Why LiteLLM + Instructor for model access.
- Why SQLGlot for SQL validation and lineage.
- Why raw snapshots are immutable and cleaning is a ledger.
