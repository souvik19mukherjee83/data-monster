# Roadmap

## Phase 0 — Scaffold

- [x] Repository layout and packaging
- [x] FastAPI health endpoints
- [x] Dockerfile and Docker Compose baseline
- [x] CI, licensing, contribution and security docs

## Phase 1 — Ingest and understand

- [x] PostgreSQL adapter with capability probe
- [x] Excel/CSV/Parquet adapter with table extraction review
- [x] Raw snapshots and profiling
- [x] Issue detection (structural, type, null, duplicate, PII)
- [x] Semantic type classification with recorded evidence
- [x] Versioned semantic catalog bound to curated snapshots
- [ ] Relationship inference and join graph

## Phase 2 — Clean and catalog

- [x] Cleaning action engine and approval gates
- [x] Curated snapshots and validation
- [x] Cleaning ledger and rollback
- [x] Source registry, profile/plan/apply, and ledger API
- [ ] Review queue and cleaning UI
- [x] Semantic catalog versions bound to curated snapshots
- [ ] Glossary terms and metric definitions
- [ ] Embeddings and hybrid retrieval

## Phase 3 — Ask and verify

- [ ] Metric registry and deterministic compiler
- [ ] Natural-language planner with structured output
- [x] SQLGlot guard and read-only execution
- [ ] Result verification and numeric grounding
- [ ] Cited answers and refusal policy

## Phase 4 — Live and production

- [ ] Checker: freshness, schema drift, data drift, PII
- [ ] Pre-flight and post-flight query checks
- [ ] Streamlit/Next.js UI
- [ ] Evaluation harness with golden questions
- [ ] Cloud deployment, backups, observability
- [ ] Additional adapters and API connectors
