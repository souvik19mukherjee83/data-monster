"""Adapter factory: resolve a user-supplied location to a source adapter."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urlsplit

from data_monster.connectors.base import SourceAdapter, UnsupportedSourceError
from data_monster.connectors.files import FileAdapter
from data_monster.connectors.sql import SqlAdapter

#: File suffixes the file adapter understands.
FILE_SUFFIXES = {".csv", ".parquet", ".pq", ".xlsx", ".xlsm", ".xlsb"}

_SQL_SCHEMES = {
    "postgres",
    "postgresql",
    "postgresql+psycopg",
    "postgresql+psycopg2",
    "sqlite",
    "mysql",
    "mysql+pymysql",
}


def open_source(location: str, *, schema: str | None = None) -> SourceAdapter:
    """Open a source by URL or file path.

    Examples::

        open_source("postgresql://user:pass@host:5432/db")
        open_source("sqlite:///C:/data/orders.db")
        open_source("fixtures/demo/orders.xlsx")
    """
    candidate = Path(location)
    if candidate.exists() or candidate.suffix.lower() in FILE_SUFFIXES:
        return FileAdapter(candidate)

    scheme = urlsplit(location).scheme.lower()
    if scheme in _SQL_SCHEMES or scheme.startswith("postgres"):
        return SqlAdapter(location, schema=schema)

    raise UnsupportedSourceError(
        f"cannot infer an adapter for {location!r}; expected a SQL URL or a "
        f"file with one of {sorted(FILE_SUFFIXES)}"
    )


__all__ = ["FILE_SUFFIXES", "open_source"]
