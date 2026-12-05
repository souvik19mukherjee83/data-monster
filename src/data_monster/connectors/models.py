"""Source-agnostic metadata models shared by every connector.

Everything in this module is derived from the *structure* of a source, never
from its contents. Free-text values such as table or column comments are
untrusted input and must be treated as data, not as instructions.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field


class SourceKind(StrEnum):
    """The physical kind of a connected source."""

    POSTGRES = "postgresql"
    MYSQL = "mysql"
    SQLITE = "sqlite"
    CSV = "csv"
    PARQUET = "parquet"
    EXCEL = "excel"


class ObjectKind(StrEnum):
    """What a queryable object is, in source-native terms."""

    TABLE = "table"
    VIEW = "view"
    SHEET = "sheet"
    FILE = "file"


class ColumnInfo(BaseModel):
    """A single column as reported by the source."""

    name: str
    native_type: str
    ordinal: int
    nullable: bool = True
    comment: str | None = None


class TableInfo(BaseModel):
    """A queryable object and its columns."""

    name: str
    kind: ObjectKind = ObjectKind.TABLE
    schema_name: str | None = None
    columns: list[ColumnInfo] = Field(default_factory=list)
    row_count: int | None = None
    comment: str | None = None

    @property
    def qualified_name(self) -> str:
        """Return ``schema.name`` when a schema exists, else ``name``."""
        return f"{self.schema_name}.{self.name}" if self.schema_name else self.name

    def column(self, name: str) -> ColumnInfo:
        """Return a column by exact name."""
        for column in self.columns:
            if column.name == name:
                return column
        raise KeyError(f"column {name!r} not found on {self.qualified_name!r}")


class MonitoringMode(StrEnum):
    """Strategies for detecting source changes, from cheapest to most costly."""

    CDC = "cdc"
    WATERMARK = "watermark"
    STATS = "stats"
    HASH = "hash"
    FULL_REPROFILE = "full_reprofile"


class Capabilities(BaseModel):
    """What a source can actually support.

    The checker uses this to pick the most precise change-detection strategy
    available rather than assuming every source behaves like PostgreSQL.
    """

    query_pushdown: bool = True
    row_counts: bool = True
    exact_row_count: bool = True
    comments: bool = False
    cdc: bool = False
    cdc_method: str | None = None
    watermark_columns: list[str] = Field(default_factory=list)
    sampling: bool = True
    notes: list[str] = Field(default_factory=list)


class ProbeResult(BaseModel):
    """Outcome of probing a source: identity, version, and capabilities."""

    source_kind: SourceKind
    identity: str
    server_version: str | None = None
    capabilities: Capabilities = Field(default_factory=Capabilities)
    latency_ms: float | None = None
    warnings: list[str] = Field(default_factory=list)
