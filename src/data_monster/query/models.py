"""Models for guarded queries over curated snapshots."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class SessionTable(BaseModel):
    """A curated table available to the query engine."""

    table: str
    columns: list[str]
    snapshot_key: str
    catalog_version: int
    row_count: int


class QueryRequest(BaseModel):
    """A read-only SQL query against curated snapshots."""

    sql: str = Field(min_length=1)
    max_rows: int = Field(default=500, ge=1, le=10_000)


class SessionTables(BaseModel):
    """Curated tables available to the query engine for one source."""

    source_id: str
    tables: list[SessionTable]


class Provenance(BaseModel):
    """Where one table in a query result came from."""

    table: str
    snapshot_key: str
    catalog_version: int
    classifier_version: str


class QueryResult(BaseModel):
    """Rows plus everything needed to explain and cite them."""

    sql: str
    columns: list[str]
    rows: list[dict[str, Any]]
    row_count: int
    truncated: bool
    elapsed_ms: float
    tables: list[Provenance] = Field(default_factory=list)
    snapshot_keys: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


__all__ = ["Provenance", "QueryRequest", "QueryResult", "SessionTable"]
