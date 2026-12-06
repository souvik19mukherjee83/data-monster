"""Guarded, read-only querying over curated snapshots."""

from data_monster.query.engine import (
    CuratedSession,
    NoCatalogError,
    execute_query,
    load_curated_session,
)
from data_monster.query.guard import QueryRejected, guard_sql, referenced_tables
from data_monster.query.models import (
    Provenance,
    QueryRequest,
    QueryResult,
    SessionTable,
    SessionTables,
)

__all__ = [
    "CuratedSession",
    "NoCatalogError",
    "Provenance",
    "QueryRejected",
    "QueryRequest",
    "QueryResult",
    "SessionTable",
    "SessionTables",
    "execute_query",
    "guard_sql",
    "load_curated_session",
    "referenced_tables",
]
