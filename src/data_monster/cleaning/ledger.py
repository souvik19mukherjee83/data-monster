"""Durable ledger of cleaning runs.

Every applied plan is recorded with the snapshots it consumed and produced, the
plan itself, the approvals, the outcomes, and a before/after validation
summary. The ledger is append-only: correcting a run means adding a new one.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4

from sqlalchemy import (
    JSON,
    Column,
    DateTime,
    Integer,
    MetaData,
    String,
    Table,
    func,
    insert,
    select,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Engine, create_engine

from data_monster.core.config import get_settings

JSON_TYPE = JSON().with_variant(JSONB(), "postgresql")

metadata = MetaData()

cleaning_runs = Table(
    "cleaning_runs",
    metadata,
    Column("id", String(36), primary_key=True),
    Column("source_id", String(64), nullable=False, index=True),
    Column("table_name", String(255), nullable=False, index=True),
    Column("status", String(32), nullable=False),
    Column("actor", String(255), nullable=False),
    Column("plan", JSON_TYPE, nullable=False),
    Column("approved", JSON_TYPE, nullable=False),
    Column("outcomes", JSON_TYPE, nullable=False),
    Column("validation", JSON_TYPE, nullable=False),
    Column("raw_snapshot_key", String(512), nullable=False),
    Column("curated_snapshot_key", String(512), nullable=False),
    Column("rows_before", Integer, nullable=False),
    Column("rows_after", Integer, nullable=False),
    Column("created_at", DateTime(timezone=True), server_default=func.now(), nullable=False),
)


class CleaningRunStatus(StrEnum):
    """Terminal state of a cleaning run."""

    COMPLETE = "complete"
    PARTIAL = "partial"
    FAILED = "failed"


@dataclass
class CleaningRun:
    """One ledger entry, before or after it is written."""

    source_id: str
    table: str
    status: CleaningRunStatus
    actor: str
    plan: dict[str, Any]
    approved: list[str]
    outcomes: list[dict[str, Any]]
    validation: dict[str, Any]
    raw_snapshot_key: str
    curated_snapshot_key: str
    rows_before: int
    rows_after: int
    id: str = field(default_factory=lambda: str(uuid4()))
    created_at: datetime | None = None


class LedgerStore:
    """SQL-backed ledger. Works on PostgreSQL in production and SQLite in tests."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    @classmethod
    def from_settings(cls) -> LedgerStore:
        return cls(create_engine(get_settings().database_url))

    def ensure_schema(self) -> None:
        metadata.create_all(self.engine)

    def record(self, run: CleaningRun) -> str:
        values = {
            "id": run.id,
            "source_id": run.source_id,
            "table_name": run.table,
            "status": run.status.value,
            "actor": run.actor,
            "plan": run.plan,
            "approved": run.approved,
            "outcomes": run.outcomes,
            "validation": run.validation,
            "raw_snapshot_key": run.raw_snapshot_key,
            "curated_snapshot_key": run.curated_snapshot_key,
            "rows_before": run.rows_before,
            "rows_after": run.rows_after,
        }
        with self.engine.begin() as connection:
            connection.execute(insert(cleaning_runs).values(**values))
        return run.id

    def get(self, run_id: str) -> dict[str, Any] | None:
        statement = select(cleaning_runs).where(cleaning_runs.c.id == run_id)
        with self.engine.connect() as connection:
            row = connection.execute(statement).mappings().first()
        return dict(row) if row else None

    def history(
        self, source_id: str, table: str | None = None, limit: int = 50
    ) -> list[dict[str, Any]]:
        statement = select(cleaning_runs).where(cleaning_runs.c.source_id == source_id)
        if table is not None:
            statement = statement.where(cleaning_runs.c.table_name == table)
        statement = statement.order_by(cleaning_runs.c.created_at.desc()).limit(limit)
        with self.engine.connect() as connection:
            rows = connection.execute(statement).mappings().all()
        return [dict(row) for row in rows]

    def recent(self, table: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        """Return the newest runs across all sources."""

        statement = select(cleaning_runs)
        if table is not None:
            statement = statement.where(cleaning_runs.c.table_name == table)
        statement = statement.order_by(cleaning_runs.c.created_at.desc()).limit(limit)
        with self.engine.connect() as connection:
            rows = connection.execute(statement).mappings().all()
        return [dict(row) for row in rows]


__all__ = ["CleaningRun", "CleaningRunStatus", "LedgerStore", "cleaning_runs", "metadata"]
