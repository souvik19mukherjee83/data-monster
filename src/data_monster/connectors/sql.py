"""SQL adapter for PostgreSQL, SQLite, and MySQL.

The adapter is read-only by construction: it issues ``SELECT`` statements and
catalog queries only. Monetisation of the connection is the caller's job.
"""

from __future__ import annotations

import time
from typing import Any

import polars as pl
from sqlalchemy import MetaData, create_engine, inspect, select, text
from sqlalchemy import Table as SaTable
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from data_monster.connectors.base import AdapterError, SourceAdapter
from data_monster.connectors.models import (
    Capabilities,
    ColumnInfo,
    ObjectKind,
    ProbeResult,
    SourceKind,
    TableInfo,
)
from data_monster.connectors.patterns import TEMPORAL_TYPE, WATERMARK_NAME

_SYSTEM_SCHEMAS = {
    "information_schema",
    "mysql",
    "performance_schema",
    "sys",
    "pg_catalog",
    "pg_toast",
}

_DRIVER_URLS = (
    ("postgres://", "postgresql+psycopg://"),
    ("postgresql://", "postgresql+psycopg://"),
    ("postgresql+psycopg2://", "postgresql+psycopg://"),
)


def normalize_url(url: str) -> str:
    """Map common URL spellings onto drivers this project ships with."""
    for prefix, replacement in _DRIVER_URLS:
        if url.startswith(prefix):
            return replacement + url[len(prefix) :]
    return url


def _kind_from_url(url: str) -> SourceKind:
    scheme = url.split(":", 1)[0].lower()
    if scheme.startswith("postgres"):
        return SourceKind.POSTGRES
    if scheme.startswith("mysql"):
        return SourceKind.MYSQL
    if scheme.startswith("sqlite"):
        return SourceKind.SQLITE
    raise AdapterError(f"unsupported SQL dialect in {url!r}")


class SqlAdapter(SourceAdapter):
    """Read-only adapter over a SQLAlchemy-accessible database."""

    def __init__(self, url: str, *, schema: str | None = None) -> None:
        self._url = normalize_url(url)
        self.kind = _kind_from_url(self._url)
        self._schema = schema
        try:
            self._engine: Engine = create_engine(self._url, pool_pre_ping=True)
            self._inspector = inspect(self._engine)
        except SQLAlchemyError as exc:  # pragma: no cover - defensive
            raise AdapterError(f"could not create engine: {exc}") from exc

    # ------------------------------------------------------------------ probe

    def probe(self) -> ProbeResult:
        started = time.perf_counter()
        capabilities = Capabilities()
        warnings: list[str] = []
        version: str | None = None

        try:
            version = self._server_version()
        except SQLAlchemyError as exc:
            warnings.append(f"could not read server version: {exc}")

        if self.kind is SourceKind.POSTGRES:
            capabilities.comments = True
            capabilities.exact_row_count = False
            capabilities.notes.append("row counts are planner estimates unless analysed")
            try:
                wal_level = self._scalar("SHOW wal_level")
            except SQLAlchemyError as exc:
                warnings.append(f"could not read wal_level: {exc}")
            else:
                if wal_level == "logical":
                    capabilities.cdc = True
                    capabilities.cdc_method = "logical_replication"
                else:
                    capabilities.notes.append(
                        f"wal_level={wal_level!r}: logical replication unavailable"
                    )

        elif self.kind is SourceKind.MYSQL:
            capabilities.comments = True
            capabilities.exact_row_count = False
            try:
                binlog_format = self._scalar("SELECT @@binlog_format")
            except SQLAlchemyError as exc:
                warnings.append(f"could not read binlog_format: {exc}")
            else:
                if str(binlog_format).upper() == "ROW":
                    capabilities.cdc = True
                    capabilities.cdc_method = "binlog_row"
                else:
                    capabilities.notes.append(
                        f"binlog_format={binlog_format!r}: row-based CDC unavailable"
                    )

        else:  # SQLite
            capabilities.comments = False
            capabilities.exact_row_count = True
            capabilities.notes.append("file-backed source: changes are detected by re-reading")

        try:
            capabilities.watermark_columns = self._detect_watermarks()
        except SQLAlchemyError as exc:
            warnings.append(f"watermark detection failed: {exc}")
        if not capabilities.watermark_columns:
            capabilities.notes.append("no timestamp-like watermark columns found")

        capabilities.sampling = True
        elapsed_ms = (time.perf_counter() - started) * 1000
        return ProbeResult(
            source_kind=self.kind,
            identity=self._engine.url.render_as_string(hide_password=True),
            server_version=version,
            capabilities=capabilities,
            latency_ms=round(elapsed_ms, 1),
            warnings=warnings,
        )

    # -------------------------------------------------------------- discovery

    def list_tables(self) -> list[TableInfo]:
        tables: list[TableInfo] = []
        for schema in self._schemas():
            for name, kind in self._objects(schema):
                try:
                    tables.append(self._describe(name, schema, kind))
                except SQLAlchemyError:
                    continue
        return sorted(tables, key=lambda item: (item.schema_name or "", item.name))

    def _describe(self, name: str, schema: str | None, kind: ObjectKind) -> TableInfo:
        columns: list[ColumnInfo] = []
        for ordinal, raw in enumerate(self._inspector.get_columns(name, schema=schema)):
            columns.append(
                ColumnInfo(
                    name=str(raw["name"]),
                    native_type=str(raw["type"]),
                    ordinal=ordinal,
                    nullable=bool(raw.get("nullable", True)),
                    comment=_as_text(raw.get("comment")),
                )
            )
        return TableInfo(
            name=name,
            kind=kind,
            schema_name=schema,
            columns=columns,
            comment=self._table_comment(name, schema),
            row_count=self.row_count(_qualified(name, schema)),
        )

    # ----------------------------------------------------------------- access

    def sample(self, table: str, limit: int = 5000) -> pl.DataFrame:
        schema, name = _split(table)
        schema = schema or self._schema
        try:
            sa_table = SaTable(name, MetaData(), schema=schema, autoload_with=self._engine)
            statement = select(sa_table).limit(limit)
            with self._engine.connect() as connection:
                result = connection.execute(statement)
                columns = list(result.keys())
                rows = [tuple(row) for row in result.fetchall()]
        except SQLAlchemyError as exc:
            raise AdapterError(f"could not sample {table!r}: {exc}") from exc
        if not rows:
            return pl.DataFrame({column: [] for column in columns})
        return pl.DataFrame(rows, schema=columns, orient="row")

    def row_count(self, table: str) -> int | None:
        schema, name = _split(table)
        schema = schema or self._schema
        try:
            if self.kind is SourceKind.POSTGRES:
                return self._postgres_estimate(name, schema)
            if self.kind is SourceKind.MYSQL:
                return self._mysql_estimate(name, schema)
            quoted = self._quote(name, schema)
            with self._engine.connect() as connection:
                value = connection.execute(text(f"SELECT COUNT(*) FROM {quoted}")).scalar()
            return int(value) if value is not None else None
        except SQLAlchemyError:
            return None

    def close(self) -> None:
        self._engine.dispose()

    # ---------------------------------------------------------------- helpers

    def _server_version(self) -> str | None:
        if self.kind is SourceKind.POSTGRES:
            return _as_text(self._scalar("SHOW server_version"))
        if self.kind is SourceKind.MYSQL:
            return _as_text(self._scalar("SELECT VERSION()"))
        return _as_text(self._scalar("SELECT sqlite_version()"))

    def _scalar(self, statement: str) -> Any:
        with self._engine.connect() as connection:
            return connection.execute(text(statement)).scalar()

    def _schemas(self) -> list[str | None]:
        if self._schema:
            return [self._schema]
        if self.kind is SourceKind.SQLITE:
            return [None]
        default = self._inspector.default_schema_name
        names = [
            schema
            for schema in self._inspector.get_schema_names()
            if schema not in _SYSTEM_SCHEMAS and not schema.startswith("pg_")
        ]
        if names:
            return names
        return [default]

    def _objects(self, schema: str | None) -> list[tuple[str, ObjectKind]]:
        objects: list[tuple[str, ObjectKind]] = [
            (name, ObjectKind.TABLE) for name in self._inspector.get_table_names(schema=schema)
        ]
        objects.extend(
            (name, ObjectKind.VIEW) for name in self._inspector.get_view_names(schema=schema)
        )
        return objects

    def _table_comment(self, name: str, schema: str | None) -> str | None:
        try:
            return _as_text(self._inspector.get_table_comment(name, schema=schema).get("text"))
        except (SQLAlchemyError, NotImplementedError):
            return None

    def _detect_watermarks(self, max_tables: int = 50) -> list[str]:
        found: list[str] = []
        for schema in self._schemas():
            for name, _kind in self._objects(schema)[:max_tables]:
                for column in self._inspector.get_columns(name, schema=schema):
                    column_name = str(column["name"])
                    if not WATERMARK_NAME.search(column_name):
                        continue
                    if not TEMPORAL_TYPE.search(str(column["type"])):
                        continue
                    prefix = f"{schema}." if schema else ""
                    found.append(f"{prefix}{name}.{column_name}")
        return found

    def _postgres_estimate(self, name: str, schema: str | None) -> int | None:
        statement = text(
            """
            SELECT c.reltuples::bigint
            FROM pg_class AS c
            JOIN pg_namespace AS n ON n.oid = c.relnamespace
            WHERE n.nspname = :schema AND c.relname = :name
            """
        )
        with self._engine.connect() as connection:
            value = connection.execute(
                statement, {"schema": schema or "public", "name": name}
            ).scalar()
        if value is None or int(value) < 0:
            return None
        return int(value)

    def _mysql_estimate(self, name: str, schema: str | None) -> int | None:
        statement = text(
            """
            SELECT TABLE_ROWS
            FROM information_schema.tables
            WHERE TABLE_SCHEMA = COALESCE(:schema, DATABASE())
              AND TABLE_NAME = :name
            """
        )
        with self._engine.connect() as connection:
            value = connection.execute(statement, {"schema": schema, "name": name}).scalar()
        return int(value) if value is not None else None

    def _quote(self, name: str, schema: str | None) -> str:
        preparer = self._engine.dialect.identifier_preparer
        quoted_name = preparer.quote(name)
        if schema:
            return f"{preparer.quote(schema)}.{quoted_name}"
        return quoted_name


def _as_text(value: Any) -> str | None:
    """Coerce driver values (bytes, numbers, None) into plain text."""
    if value is None:
        return None
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


def _qualified(name: str, schema: str | None) -> str:
    return f"{schema}.{name}" if schema else name


def _split(table: str) -> tuple[str | None, str]:
    schema, separator, name = table.rpartition(".")
    if not separator:
        return None, table
    return schema, name


__all__ = ["SqlAdapter", "normalize_url"]
