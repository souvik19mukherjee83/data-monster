"""End-to-end cleaning run: snapshot, profile, plan, apply, validate, record.

The source frame is never written back. The raw snapshot is taken before
anything is touched; the curated snapshot is taken after the approved plan is
applied; the ledger ties both to the plan and its outcomes.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from typing import Any

import polars as pl

from data_monster.cleaning.actions import CleaningResult, apply_plan
from data_monster.cleaning.ledger import CleaningRun, CleaningRunStatus, LedgerStore
from data_monster.cleaning.models import CleaningPlan
from data_monster.cleaning.planner import plan_cleaning
from data_monster.core.objectstore import ObjectStore
from data_monster.core.snapshots import SnapshotRef, write_snapshot
from data_monster.profiling import TableProfile, profile_frame


@dataclass
class CleaningRunResult:
    """Everything a caller or UI needs to explain one run."""

    run: CleaningRun
    plan: CleaningPlan
    result: CleaningResult
    raw: SnapshotRef
    curated: SnapshotRef
    profile_before: TableProfile
    profile_after: TableProfile


def summarise_validation(before: TableProfile, after: TableProfile) -> dict[str, Any]:
    return {
        "issues_before": sorted({issue.kind.value for issue in before.issues}),
        "issues_after": sorted({issue.kind.value for issue in after.issues}),
        "duplicate_rows_before": before.duplicate_rows,
        "duplicate_rows_after": after.duplicate_rows,
        "columns_before": before.column_count,
        "columns_after": after.column_count,
    }


def _status(result: CleaningResult) -> CleaningRunStatus:
    if result.failed:
        return CleaningRunStatus.FAILED
    if result.awaiting_approval:
        return CleaningRunStatus.PARTIAL
    return CleaningRunStatus.COMPLETE


def draft_plan(frame: pl.DataFrame, table: str) -> CleaningPlan:
    """Profile a frame and propose a plan without touching storage."""

    return plan_cleaning(profile_frame(frame, table), frame)


def run_cleaning(
    frame: pl.DataFrame,
    *,
    table: str,
    source_id: str,
    store: ObjectStore,
    ledger: LedgerStore,
    plan: CleaningPlan | None = None,
    approved: Collection[str] = (),
    actor: str = "system",
) -> CleaningRunResult:
    """Snapshot, clean, validate, and record ``frame`` in one transaction-free pass."""

    if plan is not None and plan.table != table:
        raise ValueError(f"plan is for table {plan.table!r}, not {table!r}")

    raw = write_snapshot(frame, store, source_id=source_id, table=table, layer="raw")
    profile_before = profile_frame(frame, table)
    resolved_plan = plan or plan_cleaning(profile_before, frame)
    result = apply_plan(frame, resolved_plan, approved=approved)
    profile_after = profile_frame(result.frame, table)
    curated = write_snapshot(result.frame, store, source_id=source_id, table=table, layer="curated")

    run = CleaningRun(
        source_id=source_id,
        table=table,
        status=_status(result),
        actor=actor,
        plan=resolved_plan.model_dump(mode="json"),
        approved=sorted(approved),
        outcomes=[outcome.model_dump(mode="json") for outcome in result.outcomes],
        validation=summarise_validation(profile_before, profile_after)
        | {
            "rows_before": raw.row_count,
            "rows_after": curated.row_count,
        },
        raw_snapshot_key=raw.key,
        curated_snapshot_key=curated.key,
        rows_before=raw.row_count,
        rows_after=curated.row_count,
    )
    ledger.ensure_schema()
    ledger.record(run)

    return CleaningRunResult(
        run=run,
        plan=resolved_plan,
        result=result,
        raw=raw,
        curated=curated,
        profile_before=profile_before,
        profile_after=profile_after,
    )


__all__ = ["CleaningRunResult", "run_cleaning", "summarise_validation"]
