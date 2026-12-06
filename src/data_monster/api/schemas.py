"""Request and response models for the public API."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from data_monster.cleaning.models import CleaningAction, CleaningPlan
from data_monster.connectors.models import Capabilities, TableInfo
from data_monster.profiling.models import DataIssue, TableProfile
from data_monster.semantics.models import ColumnSemantics


class HealthResponse(BaseModel):
    """Liveness or readiness state of the API instance."""

    status: str
    service: str
    version: str
    environment: str
    checks: dict[str, Any] = Field(default_factory=dict)


class SourceCreate(BaseModel):
    """Register and probe a new source."""

    model_config = ConfigDict(populate_by_name=True)

    name: str = Field(min_length=1, max_length=255)
    location: str = Field(
        min_length=1,
        description="SQL URL or path to a CSV, Parquet, or Excel file.",
    )
    schema_name: str | None = Field(
        default=None,
        alias="schema",
        description="Scope a database source to one schema instead of every schema.",
    )


class SourceOut(BaseModel):
    """A connected source, with credentials masked."""

    id: str
    name: str
    kind: str
    location: str
    identity: str
    server_version: str | None = None
    schema_name: str | None = None
    capabilities: Capabilities
    created_at: datetime | None = None
    probed_at: datetime | None = None


class SourceList(BaseModel):
    sources: list[SourceOut]


class TableList(BaseModel):
    source_id: str
    tables: list[TableInfo]


class TableProfileOut(TableProfile):
    """Profile plus the source and sample size it came from."""

    source_id: str
    sample_rows: int


class PlanOut(BaseModel):
    """A proposed plan, derived from a fresh profile of a bounded sample."""

    source_id: str
    table: str
    sample_rows: int
    plan: CleaningPlan
    issues: list[DataIssue]
    pending_approval: list[str]


class CleanRequest(BaseModel):
    """Apply a plan to a fresh sample of the source table."""

    approved: list[str] = Field(default_factory=list)
    actor: str = Field(default="api-user", min_length=1, max_length=255)
    limit: int = Field(default=100_000, ge=1, le=1_000_000)


class ActionOutcomeOut(BaseModel):
    action_id: str
    kind: str
    column: str | None = None
    status: str
    values_changed: int = 0
    rows_removed: int = 0
    failed_values: int = 0
    error: str | None = None


class RunSummary(BaseModel):
    """A ledger entry without the plan and per-action outcomes."""

    id: str
    source_id: str
    table: str
    status: str
    actor: str
    rows_before: int
    rows_after: int
    validation: dict[str, Any]
    raw_snapshot_key: str
    curated_snapshot_key: str
    created_at: datetime | None = None


class RunDetail(RunSummary):
    plan: dict[str, Any]
    approved: list[str]
    outcomes: list[dict[str, Any]]


class RunList(BaseModel):
    runs: list[RunSummary]


class RunCreated(BaseModel):
    """The result of one cleaning run, including the plan that was applied."""

    run: RunDetail
    plan: CleaningPlan
    actions: list[ActionOutcomeOut]
    issues_before: list[DataIssue]
    issues_after: list[DataIssue]


class RowsOut(BaseModel):
    """A page of a stored snapshot."""

    run_id: str
    layer: str
    columns: list[str]
    rows: list[dict[str, Any]]
    offset: int
    limit: int
    total: int


class CleanActionResult(BaseModel):
    """Plan actions with resubmittable ids, for a review UI."""

    actions: list[CleaningAction]
    requires_approval: bool


class CatalogEntryOut(BaseModel):
    """One versioned semantic interpretation of a table snapshot."""

    id: str
    version: int
    created_at: datetime | None = None
    source_id: str
    table: str
    snapshot_key: str
    classifier_version: str
    row_count: int
    primary_key: str | None = None
    columns: list[ColumnSemantics]
    notes: list[str] = Field(default_factory=list)


class CatalogList(BaseModel):
    entries: list[CatalogEntryOut]
