"""Models for proposed and applied cleaning actions.

A plan is data, not code: every action is a small, named transformation with
explicit parameters, a risk level, and the profile issue that motivated it.
That keeps plans serialisable, reviewable, and replayable from the ledger.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from data_monster.profiling.models import IssueKind


class ActionKind(StrEnum):
    """Closed vocabulary of deterministic cleaning actions."""

    TRIM_WHITESPACE = "trim_whitespace"
    EMPTY_TO_NULL = "empty_to_null"
    SENTINEL_TO_NULL = "sentinel_to_null"
    NORMALIZE_CASE = "normalize_case"
    STRIP_CURRENCY = "strip_currency"
    CAST_NUMERIC = "cast_numeric"
    PARSE_DATE = "parse_date"
    MAP_VALUES = "map_values"
    DEDUPLICATE_ROWS = "deduplicate_rows"
    DROP_COLUMN = "drop_column"


class RiskLevel(StrEnum):
    """How much damage a wrong call can do."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class CaseMode(StrEnum):
    LOWER = "lower"
    UPPER = "upper"
    TITLE = "title"


class CleaningAction(BaseModel):
    """One reversible transformation of one column, or of whole rows."""

    id: str
    kind: ActionKind
    column: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    reason: str = ""
    risk: RiskLevel = RiskLevel.LOW
    issue: IssueKind | None = None

    @property
    def requires_approval(self) -> bool:
        return self.risk is not RiskLevel.LOW


class CleaningPlan(BaseModel):
    """Ordered actions for one table, derived from a profile."""

    table: str
    actions: list[CleaningAction] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)

    def pending_approval(self) -> list[CleaningAction]:
        return [action for action in self.actions if action.requires_approval]

    def action(self, action_id: str) -> CleaningAction:
        for action in self.actions:
            if action.id == action_id:
                return action
        raise KeyError(f"no action {action_id!r} in plan for {self.table}")


class OutcomeStatus(StrEnum):
    APPLIED = "applied"
    AWAITING_APPROVAL = "awaiting_approval"
    SKIPPED = "skipped"
    FAILED = "failed"


class ActionOutcome(BaseModel):
    """What actually happened when one action was applied to the frame."""

    action_id: str
    kind: ActionKind
    column: str | None = None
    status: OutcomeStatus
    values_changed: int = 0
    rows_removed: int = 0
    failed_values: int = 0
    sample: list[tuple[str, str]] = Field(default_factory=list)
    error: str | None = None
