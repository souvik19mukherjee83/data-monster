"""Semantic meaning inferred for a table and its columns.

Semantic typing is deterministic and evidence-based in this version: the
classifier uses dtypes, value shapes, and column names, and records why it
chose each type. An LLM may later propose a type, but only as advisory
evidence that a human or a stronger check can confirm.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field

#: Bump when classification rules change so the same snapshot yields a new
#: catalog version instead of silently reusing an older interpretation.
CLASSIFIER_VERSION = "semantics-v2"


class SemanticType(StrEnum):
    """Closed vocabulary of column meanings the platform understands."""

    IDENTIFIER = "identifier"
    EMAIL = "email"
    PHONE = "phone"
    CURRENCY = "currency"
    CURRENCY_CODE = "currency_code"
    QUANTITY = "quantity"
    PERCENTAGE = "percentage"
    DATE = "date"
    DATETIME = "datetime"
    BOOLEAN = "boolean"
    COUNTRY_CODE = "country_code"
    URL = "url"
    STATUS = "status"
    NAME = "name"
    ADDRESS = "address"
    TEXT = "text"
    UNKNOWN = "unknown"


class EvidenceSource(StrEnum):
    """Where a classification hint came from."""

    DTYPE = "dtype"
    VALUES = "values"
    COLUMN_NAME = "column_name"
    PROFILE = "profile"


class TypeEvidence(BaseModel):
    """One reason to believe a column has a semantic type."""

    source: EvidenceSource
    detail: str
    weight: float = 0.0


class ColumnSemantics(BaseModel):
    """Semantic interpretation of one column."""

    name: str
    dtype: str
    semantic_type: SemanticType
    confidence: float = Field(ge=0.0, le=1.0)
    null_fraction: float = 0.0
    distinct_count: int = 0
    samples: list[str] = Field(default_factory=list)
    evidence: list[TypeEvidence] = Field(default_factory=list)
    is_pii: bool = False
    is_metric: bool = False
    is_dimension: bool = False
    is_time: bool = False


class TableSemantics(BaseModel):
    """A semantic catalog entry for one table version."""

    source_id: str
    table: str
    snapshot_key: str
    row_count: int
    classifier_version: str = CLASSIFIER_VERSION
    columns: list[ColumnSemantics] = Field(default_factory=list)
    primary_key: str | None = None
    notes: list[str] = Field(default_factory=list)

    def column(self, name: str) -> ColumnSemantics:
        for column in self.columns:
            if column.name == name:
                return column
        raise KeyError(f"no column {name!r} in catalog entry for {self.table!r}")

    @property
    def metrics(self) -> list[ColumnSemantics]:
        return [column for column in self.columns if column.is_metric]

    @property
    def dimensions(self) -> list[ColumnSemantics]:
        return [column for column in self.columns if column.is_dimension]

    @property
    def time_columns(self) -> list[ColumnSemantics]:
        return [column for column in self.columns if column.is_time]


__all__ = [
    "CLASSIFIER_VERSION",
    "ColumnSemantics",
    "EvidenceSource",
    "SemanticType",
    "TableSemantics",
    "TypeEvidence",
]
