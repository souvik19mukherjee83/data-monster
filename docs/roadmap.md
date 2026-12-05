# Roadmap

## Phase 0 — Scaffold (current)

- [x] Repository layout and packaging
- [x] FastAPI health endpoints
- [x] Dockerfile and Docker Compose baseline
- [x] CI, licensing, contribution and security docs

## Phase 1 — Ingest and understand

- [ ] PostgreSQL adapter with capability probe
- [ ] Excel/CSV/Parquet adapter with table extraction review
- [ ] Raw snapshots and profiling
- [ ] Issue detection (structural, type, null, duplicate, PII)
- [ ] Semantic type registry and classification
- [ ] Relationship inference and join graph

## Phase 2 — Clean and catalog

- [ ] Cleaning action engine and review queue
- [ ] Curated snapshots and validation
- [ ] Cleaning ledger and rollback
- [ ] Semantic catalog and glossary
- [ ] Embeddings and hybrid retrieval

## Phase 3 — Ask and verify

- [ ] Metric registry and deterministic compiler
- [ ] Natural-language planner with structured output
- [ ] SQLGlot guard and read-only execution
- [ ] Result verification and numeric grounding
- [ ] Cited answers and refusal policy

## Phase 4 — Live and production

- [ ] Checker: freshness, schema drift, data drift, PII
- [ ] Pre-flight and post-flight query checks
- [ ] Streamlit/Next.js UI
- [ ] Evaluation harness with golden questions
- [ ] Cloud deployment, backups, observability
- [ ] Additional adapters and API connectors
