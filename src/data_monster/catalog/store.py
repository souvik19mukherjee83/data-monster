"""Versioned semantic catalog storage.

A catalog entry is bound to one curated snapshot. Re-cleaning a table produces
a new snapshot and therefore a new catalog version; older versions stay
readable so a past answer can be reproduced against the data it was based on.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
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
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Engine, create_engine

from data_monster.core.config import get_settings
from data_monster.semantics.models import TableSemantics

JSON_TYPE = JSON().with_variant(JSONB(), "postgresql")

metadata = MetaData()

catalog_versions = Table(
    "catalog_versions",
    metadata,
    Column("id", String(36), primary_key=True),
    Column("source_id", String(64), nullable=False, index=True),
    Column("table_name", String(255), nullable=False, index=True),
    Column("snapshot_key", String(512), nullable=False),
    Column("classifier_version", String(64), nullable=False),
    Column("version", Integer, nullable=False),
    Column("payload", JSON_TYPE, nullable=False),
    Column("created_at", DateTime(timezone=True), server_default=func.now(), nullable=False),
)


@dataclass
class CatalogVersion:
    """One stored interpretation of one table snapshot."""

    source_id: str
    table: str
    snapshot_key: str
    classifier_version: str
    version: int
    payload: dict[str, Any]
    id: str = field(default_factory=lambda: str(uuid4()))
    created_at: datetime | None = None

    def to_public(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "version": self.version,
            "created_at": self.created_at,
            **self.payload,
        }


class CatalogStore:
    """SQL-backed catalog. PostgreSQL in production, SQLite in tests."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    @classmethod
    def from_settings(cls) -> CatalogStore:
        return cls(create_engine(get_settings().database_url))

    def ensure_schema(self) -> None:
        metadata.create_all(self.engine)
        if self.engine.dialect.name == "postgresql":
            from sqlalchemy import inspect

            existing = {
                column["name"] for column in inspect(self.engine).get_columns("catalog_versions")
            }
            if "classifier_version" not in existing:
                # Alpha-stage upgrade from the snapshot-keyed catalog.
                with self.engine.begin() as connection:
                    connection.execute(
                        text(
                            "ALTER TABLE catalog_versions ADD COLUMN classifier_version "
                            "VARCHAR(64) NOT NULL DEFAULT 'semantics-v1'"
                        )
                    )
                    connection.execute(
                        text(
                            "ALTER TABLE catalog_versions DROP CONSTRAINT IF EXISTS "
                            "uq_catalog_snapshot"
                        )
                    )

    def record(self, semantics: TableSemantics) -> CatalogVersion:
        """Store a new version, or return the existing one for this snapshot."""

        existing = self._by_snapshot(
            semantics.source_id,
            semantics.table,
            semantics.snapshot_key,
            semantics.classifier_version,
        )
        if existing is not None:
            return existing

        version = self._next_version(semantics.source_id, semantics.table)
        entry = CatalogVersion(
            source_id=semantics.source_id,
            table=semantics.table,
            snapshot_key=semantics.snapshot_key,
            classifier_version=semantics.classifier_version,
            version=version,
            payload=semantics.model_dump(mode="json"),
        )
        with self.engine.begin() as connection:
            connection.execute(
                insert(catalog_versions).values(
                    id=entry.id,
                    source_id=entry.source_id,
                    table_name=entry.table,
                    snapshot_key=entry.snapshot_key,
                    classifier_version=entry.classifier_version,
                    version=entry.version,
                    payload=entry.payload,
                )
            )
        stored = self.get(entry.id)
        assert stored is not None
        return stored

    def get(self, catalog_id: str) -> CatalogVersion | None:
        statement = select(catalog_versions).where(catalog_versions.c.id == catalog_id)
        with self.engine.connect() as connection:
            row = connection.execute(statement).mappings().first()
        return self._from_row(row) if row else None

    def latest(self, source_id: str, table: str | None = None) -> list[CatalogVersion]:
        """Newest version of every table, or of one named table."""

        statement = select(catalog_versions).where(catalog_versions.c.source_id == source_id)
        if table is not None:
            statement = statement.where(catalog_versions.c.table_name == table)
        statement = statement.order_by(
            catalog_versions.c.table_name, catalog_versions.c.version.desc()
        )
        with self.engine.connect() as connection:
            rows = connection.execute(statement).mappings().all()
        latest: dict[str, CatalogVersion] = {}
        for row in rows:
            entry = self._from_row(row)
            latest.setdefault(entry.table, entry)
        if table is not None:
            return [latest[table]] if table in latest else []
        return [latest[name] for name in sorted(latest)]

    def history(
        self, source_id: str, table: str | None = None, limit: int = 50
    ) -> list[CatalogVersion]:
        statement = select(catalog_versions).where(catalog_versions.c.source_id == source_id)
        if table is not None:
            statement = statement.where(catalog_versions.c.table_name == table)
        statement = statement.order_by(catalog_versions.c.created_at.desc()).limit(limit)
        with self.engine.connect() as connection:
            rows = connection.execute(statement).mappings().all()
        return [self._from_row(row) for row in rows]

    def _by_snapshot(
        self,
        source_id: str,
        table: str,
        snapshot_key: str,
        classifier_version: str,
    ) -> CatalogVersion | None:
        statement = select(catalog_versions).where(
            catalog_versions.c.source_id == source_id,
            catalog_versions.c.table_name == table,
            catalog_versions.c.snapshot_key == snapshot_key,
            catalog_versions.c.classifier_version == classifier_version,
        )
        with self.engine.connect() as connection:
            row = connection.execute(statement).mappings().first()
        return self._from_row(row) if row else None

    def _next_version(self, source_id: str, table: str) -> int:
        statement = select(func.max(catalog_versions.c.version)).where(
            catalog_versions.c.source_id == source_id,
            catalog_versions.c.table_name == table,
        )
        with self.engine.connect() as connection:
            current = connection.execute(statement).scalar()
        return int(current or 0) + 1

    @staticmethod
    def _from_row(row: Any) -> CatalogVersion:
        return CatalogVersion(
            id=row["id"],
            source_id=row["source_id"],
            table=row["table_name"],
            snapshot_key=row["snapshot_key"],
            classifier_version=row["classifier_version"],
            version=row["version"],
            payload=row["payload"],
            created_at=row["created_at"],
        )


__all__ = ["CatalogStore", "CatalogVersion", "catalog_versions", "metadata"]
