"""Registry of connected sources.

A source is identified by a stable hash of its location, which is the same id
the ledger and the object-store snapshots use. Locations can contain
credentials, so responses must only ever expose :func:`mask_location` output.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from sqlalchemy import (
    JSON,
    Column,
    DateTime,
    MetaData,
    String,
    Table,
    delete,
    func,
    insert,
    select,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Engine, create_engine

from data_monster.core.config import get_settings
from data_monster.core.snapshots import source_id_for

JSON_TYPE = JSON().with_variant(JSONB(), "postgresql")

metadata = MetaData()

sources = Table(
    "sources",
    metadata,
    Column("id", String(64), primary_key=True),
    Column("name", String(255), nullable=False),
    Column("kind", String(32), nullable=False),
    Column("location", String(2048), nullable=False, unique=True),
    Column("schema_name", String(255)),
    Column("identity", String(512), nullable=False),
    Column("server_version", String(255)),
    Column("capabilities", JSON_TYPE, nullable=False),
    Column("created_at", DateTime(timezone=True), server_default=func.now(), nullable=False),
    Column("probed_at", DateTime(timezone=True), server_default=func.now(), nullable=False),
)

#: Query parameters that are known to carry credentials.
_SECRET_QUERY_KEYS = {"password", "passwd", "pwd", "token", "secret", "key", "apikey"}


def mask_location(location: str) -> str:
    """Redact credentials from a source location before showing it to a user."""

    if "://" not in location:
        return location
    parts = urlsplit(location)
    netloc = parts.netloc
    if "@" in netloc:
        userinfo, host = netloc.rsplit("@", 1)
        user = userinfo.split(":", 1)[0]
        netloc = f"{user}:***@{host}"
    query = parts.query
    if query:
        pairs = []
        for pair in query.split("&"):
            key = pair.split("=", 1)[0]
            if key.lower() in _SECRET_QUERY_KEYS:
                pairs.append(f"{key}=***")
            else:
                pairs.append(pair)
        query = "&".join(pairs)
    return urlunsplit((parts.scheme, netloc, parts.path, query, parts.fragment))


@dataclass
class SourceRecord:
    """A connected source as stored in the metadata database."""

    name: str
    kind: str
    location: str
    identity: str
    capabilities: dict[str, Any]
    server_version: str | None = None
    schema_name: str | None = None
    id: str = field(default="")
    created_at: datetime | None = None
    probed_at: datetime | None = None

    def __post_init__(self) -> None:
        if not self.id:
            self.id = source_id_for(self.location)

    def to_public(self) -> dict[str, Any]:
        """Return a serialisable view with credentials masked."""

        return {
            "id": self.id,
            "name": self.name,
            "kind": self.kind,
            "location": mask_location(self.location),
            "identity": self.identity,
            "server_version": self.server_version,
            "schema_name": self.schema_name,
            "capabilities": self.capabilities,
            "created_at": self.created_at,
            "probed_at": self.probed_at,
        }


class SourceRegistry:
    """Persist connected sources and their last probe results."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    @classmethod
    def from_settings(cls) -> SourceRegistry:
        return cls(create_engine(get_settings().database_url))

    def ensure_schema(self) -> None:
        metadata.create_all(self.engine)
        # Alpha-stage compatibility: add columns introduced after a table was
        # first created locally, without requiring a migration step yet.
        from sqlalchemy import inspect

        existing = {column["name"] for column in inspect(self.engine).get_columns("sources")}
        if "schema_name" not in existing:
            with self.engine.begin() as connection:
                connection.execute(text("ALTER TABLE sources ADD COLUMN schema_name VARCHAR(255)"))

    def add(self, record: SourceRecord) -> SourceRecord:
        values = {
            "id": record.id,
            "name": record.name,
            "kind": record.kind,
            "location": record.location,
            "schema_name": record.schema_name,
            "identity": record.identity,
            "server_version": record.server_version,
            "capabilities": record.capabilities,
        }
        update_values = {
            "name": values["name"],
            "kind": values["kind"],
            "schema_name": values["schema_name"],
            "identity": values["identity"],
            "server_version": values["server_version"],
            "capabilities": values["capabilities"],
            "probed_at": func.now(),
        }
        if self.engine.dialect.name == "postgresql":
            statement = pg_insert(sources).values(**values)
            statement = statement.on_conflict_do_update(
                index_elements=[sources.c.id],
                set_=update_values,
            )
        elif self.engine.dialect.name == "sqlite":
            statement = sqlite_insert(sources).values(**values)
            statement = statement.on_conflict_do_update(
                index_elements=[sources.c.id],
                set_=update_values,
            )
        else:
            statement = insert(sources).values(**values)
        with self.engine.begin() as connection:
            connection.execute(statement)
        return self.get(record.id) or record

    def get(self, source_id: str) -> SourceRecord | None:
        statement = select(sources).where(sources.c.id == source_id)
        with self.engine.connect() as connection:
            row = connection.execute(statement).mappings().first()
        return self._from_row(row) if row else None

    def list(self) -> list[SourceRecord]:
        statement = select(sources).order_by(sources.c.name)
        with self.engine.connect() as connection:
            rows = connection.execute(statement).mappings().all()
        return [self._from_row(row) for row in rows]

    def remove(self, source_id: str) -> bool:
        statement = delete(sources).where(sources.c.id == source_id)
        with self.engine.begin() as connection:
            result = connection.execute(statement)
        return bool(result.rowcount)

    @staticmethod
    def _from_row(row: Any) -> SourceRecord:
        return SourceRecord(
            id=row["id"],
            name=row["name"],
            kind=row["kind"],
            location=row["location"],
            identity=row["identity"],
            server_version=row["server_version"],
            schema_name=row["schema_name"],
            capabilities=row["capabilities"],
            created_at=row["created_at"],
            probed_at=row["probed_at"],
        )


__all__ = [
    "SourceRecord",
    "SourceRegistry",
    "mask_location",
    "metadata",
    "sources",
]
