"""Execute guarded SQL over curated snapshots in an isolated DuckDB session.

Queries never touch the source database. The engine loads the latest curated
Parquet snapshot for each cataloged table into an in-memory DuckDB database
with external access disabled, then runs one validated SELECT against it.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from datetime import date, datetime
from datetime import time as time_of_day
from decimal import Decimal
from typing import Any

import duckdb
import polars as pl

from data_monster.catalog import CatalogStore
from data_monster.core.objectstore import ObjectStore
from data_monster.core.snapshots import read_snapshot
from data_monster.query.guard import QueryRejected, guard_sql, referenced_tables
from data_monster.query.models import Provenance, QueryResult, SessionTable

MAX_COLUMNS = 200


class NoCatalogError(LookupError):
    """Raised when a source has no curated snapshots to query yet."""


@dataclass
class CuratedSession:
    """The tables and provenance behind one query session."""

    source_id: str
    tables: dict[str, pl.DataFrame]
    provenance: dict[str, Provenance]
    catalog_versions: dict[str, int] = field(default_factory=dict)

    def info(self) -> list[SessionTable]:
        return [
            SessionTable(
                table=name,
                columns=list(frame.columns),
                snapshot_key=self.provenance[name].snapshot_key,
                catalog_version=self.provenance[name].catalog_version,
                row_count=frame.height,
            )
            for name, frame in sorted(self.tables.items())
        ]


def load_curated_session(
    *,
    source_id: str,
    catalog: CatalogStore,
    store: ObjectStore,
) -> CuratedSession:
    """Load the newest cataloged snapshot of every table for a source."""

    entries = catalog.latest(source_id)
    if not entries:
        raise NoCatalogError(
            "no curated snapshots are cataloged for this source; run cleaning and "
            "build a catalog entry first"
        )

    tables: dict[str, pl.DataFrame] = {}
    provenance: dict[str, Provenance] = {}
    versions: dict[str, int] = {}
    for entry in entries:
        frame = read_snapshot(store, entry.snapshot_key)
        tables[entry.table] = frame
        versions[entry.table] = entry.version
        provenance[entry.table] = Provenance(
            table=entry.table,
            snapshot_key=entry.snapshot_key,
            catalog_version=entry.version,
            classifier_version=entry.classifier_version,
        )
    return CuratedSession(
        source_id=source_id,
        tables=tables,
        provenance=provenance,
        catalog_versions=versions,
    )


def _json_value(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (datetime, date, time_of_day)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, bytes):
        return value.hex()
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return None
    if isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def execute_query(
    session: CuratedSession,
    sql: str,
    *,
    max_rows: int = 500,
    memory_limit: str = "2GB",
) -> QueryResult:
    """Validate and run one query against the session's curated tables."""

    if max_rows < 1:
        raise QueryRejected("max_rows must be positive")

    guarded = guard_sql(
        sql,
        allowed_tables=session.tables.keys(),
        max_rows=max_rows + 1,
    )
    started = time.perf_counter()
    connection = duckdb.connect(config={"enable_external_access": "false"})
    try:
        connection.execute(f"SET memory_limit = '{memory_limit}'")
        connection.execute("SET threads = 2")
        for name, frame in session.tables.items():
            connection.register(name, frame)
        try:
            cursor = connection.execute(guarded)
            description = cursor.description or []
            columns = [column[0] for column in description]
            fetched = cursor.fetchmany(max_rows + 1)
        except duckdb.Error as exc:
            raise QueryRejected(f"query failed: {exc}") from exc
    finally:
        connection.close()
    elapsed_ms = round((time.perf_counter() - started) * 1000, 1)

    if len(columns) > MAX_COLUMNS:
        raise QueryRejected(f"query returns {len(columns)} columns; limit is {MAX_COLUMNS}")

    truncated = len(fetched) > max_rows
    rows = [
        {column: _json_value(value) for column, value in zip(columns, row, strict=True)}
        for row in fetched[:max_rows]
    ]

    used = referenced_tables(guarded)
    provenance = [session.provenance[name] for name in sorted(used) if name in session.provenance]
    notes: list[str] = []
    if truncated:
        notes.append(f"result truncated to {max_rows} rows")
    if not rows:
        notes.append("query returned no rows")

    return QueryResult(
        sql=guarded,
        columns=columns,
        rows=rows,
        row_count=len(rows),
        truncated=truncated,
        elapsed_ms=elapsed_ms,
        tables=provenance,
        snapshot_keys=[item.snapshot_key for item in provenance],
        notes=notes,
    )


__all__ = [
    "CuratedSession",
    "NoCatalogError",
    "execute_query",
    "load_curated_session",
]
