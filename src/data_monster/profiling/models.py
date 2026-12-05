"""Profiles and issues produced by the profiling stage."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field


class Severity(StrEnum):
    """How urgently a human should look at an issue."""

    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


class IssueKind(StrEnum):
    """Deterministic issue categories.

    Cleaning actions are keyed by these values, so the enum is a closed
    vocabulary: new kinds require an explicit code change and a migration.
    """

    NULLS = "nulls"
    EMPTY_STRINGS = "empty_strings"
    WHITESPACE = "whitespace"
    DUPLICATE_ROWS = "duplicate_rows"
    CONSTANT_COLUMN = "constant_column"
    SENTINEL_VALUES = "sentinel_values"
    NUMERIC_TEXT = "numeric_text"
    DATE_TEXT = "date_text"
    INCONSISTENT_CASING = "inconsistent_casing"
    PII_EMAIL = "pii_email"
    PII_PHONE = "pii_phone"


class DataIssue(BaseModel):
    """A concrete, counted problem found in a table or column."""

    kind: IssueKind
    severity: Severity
    message: str
    column: str | None = None
    count: int = 0
    fraction: float | None = None
    evidence: list[str] = Field(default_factory=list)


class ColumnProfile(BaseModel):
    """Statistical summary of one column over the profiled sample."""

    name: str
    dtype: str
    null_count: int
    null_fraction: float
    distinct_count: int
    minimum: str | None = None
    maximum: str | None = None
    mean: float | None = None
    top_values: list[tuple[str, int]] = Field(default_factory=list)
    issues: list[DataIssue] = Field(default_factory=list)


class TableProfile(BaseModel):
    """Summary of one table, plus every issue worth reviewing."""

    table: str
    row_count: int
    column_count: int
    duplicate_rows: int
    columns: list[ColumnProfile] = Field(default_factory=list)
    issues: list[DataIssue] = Field(default_factory=list)
    elapsed_ms: float = 0.0
