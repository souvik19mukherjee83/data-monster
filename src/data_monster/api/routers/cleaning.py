"""Profiling, plan review, cleaning runs, and stored snapshots."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status

from data_monster.api.deps import get_ledger, get_object_store, get_registry
from data_monster.api.routers.sources import _record
from data_monster.api.schemas import (
    ActionOutcomeOut,
    CleanRequest,
    PlanOut,
    RowsOut,
    RunCreated,
    RunDetail,
    RunList,
    RunSummary,
    TableProfileOut,
)
from data_monster.cleaning import LedgerStore, draft_plan, run_cleaning
from data_monster.connectors import AdapterError, open_source
from data_monster.core.metadata import SourceRecord, SourceRegistry
from data_monster.core.objectstore import ObjectStore
from data_monster.core.snapshots import read_snapshot
from data_monster.profiling import profile_frame

router = APIRouter(tags=["cleaning"])

DEFAULT_SAMPLE_LIMIT = 10_000


def _sample(record: SourceRecord, table: str, limit: int):
    try:
        with open_source(record.location, schema=record.schema_name) as adapter:
            return adapter.sample(table, limit=limit)
    except AdapterError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


def _summary(row: dict[str, Any]) -> RunSummary:
    return RunSummary(
        id=row["id"],
        source_id=row["source_id"],
        table=row["table_name"],
        status=row["status"],
        actor=row["actor"],
        rows_before=row["rows_before"],
        rows_after=row["rows_after"],
        validation=row["validation"],
        raw_snapshot_key=row["raw_snapshot_key"],
        curated_snapshot_key=row["curated_snapshot_key"],
        created_at=row["created_at"],
    )


def _detail(row: dict[str, Any]) -> RunDetail:
    return RunDetail(
        **_summary(row).model_dump(),
        plan=row["plan"],
        approved=row["approved"],
        outcomes=row["outcomes"],
    )


@router.get(
    "/sources/{source_id}/tables/{table}/profile",
    response_model=TableProfileOut,
)
def profile_table(
    source_id: str,
    table: str,
    limit: int = Query(default=DEFAULT_SAMPLE_LIMIT, ge=1, le=1_000_000),
    registry: SourceRegistry = Depends(get_registry),
) -> TableProfileOut:
    """Profile a bounded sample without storing anything."""

    record = _record(registry, source_id)
    frame = _sample(record, table, limit)
    profile = profile_frame(frame, table)
    return TableProfileOut(
        source_id=source_id,
        sample_rows=frame.height,
        **profile.model_dump(),
    )


@router.post(
    "/sources/{source_id}/tables/{table}/plan",
    response_model=PlanOut,
)
def plan_table(
    source_id: str,
    table: str,
    limit: int = Query(default=DEFAULT_SAMPLE_LIMIT, ge=1, le=1_000_000),
    registry: SourceRegistry = Depends(get_registry),
) -> PlanOut:
    """Propose a deterministic cleaning plan for human review."""

    record = _record(registry, source_id)
    frame = _sample(record, table, limit)
    plan = draft_plan(frame, table)
    return PlanOut(
        source_id=source_id,
        table=table,
        sample_rows=frame.height,
        plan=plan,
        issues=profile_frame(frame, table).issues,
        pending_approval=[action.id for action in plan.pending_approval()],
    )


@router.post(
    "/sources/{source_id}/tables/{table}/runs",
    response_model=RunCreated,
    status_code=status.HTTP_201_CREATED,
)
def clean_table(
    source_id: str,
    table: str,
    body: CleanRequest,
    registry: SourceRegistry = Depends(get_registry),
    ledger: LedgerStore = Depends(get_ledger),
    store: ObjectStore = Depends(get_object_store),
) -> RunCreated:
    """Snapshot, clean, validate, and record one table.

    The source is only read. Low-risk actions apply automatically; medium- and
    high-risk actions apply only when their ids appear in ``approved``.
    """

    record = _record(registry, source_id)
    frame = _sample(record, table, body.limit)
    plan = draft_plan(frame, table)
    unknown = set(body.approved) - {action.id for action in plan.actions}
    if unknown:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"approved ids not in plan: {sorted(unknown)}",
        )

    result = run_cleaning(
        frame,
        table=table,
        source_id=record.id,
        store=store,
        ledger=ledger,
        plan=plan,
        approved=body.approved,
        actor=body.actor,
    )

    outcomes = [
        ActionOutcomeOut(
            action_id=item.action_id,
            kind=item.kind.value,
            column=item.column,
            status=item.status.value,
            values_changed=item.values_changed,
            rows_removed=item.rows_removed,
            failed_values=item.failed_values,
            error=item.error,
        )
        for item in result.result.outcomes
    ]
    stored = ledger.get(result.run.id)
    assert stored is not None  # just recorded in this request

    return RunCreated(
        run=_detail(stored),
        plan=result.plan,
        actions=outcomes,
        issues_before=result.profile_before.issues,
        issues_after=result.profile_after.issues,
    )


@router.get("/runs", response_model=RunList)
def list_runs(
    source_id: str | None = None,
    table: str | None = None,
    limit: int = Query(default=50, ge=1, le=500),
    ledger: LedgerStore = Depends(get_ledger),
) -> RunList:
    if source_id:
        rows = ledger.history(source_id, table=table, limit=limit)
    else:
        rows = ledger.recent(table=table, limit=limit)
    return RunList(runs=[_summary(row) for row in rows])


@router.get("/runs/{run_id}", response_model=RunDetail)
def get_run(
    run_id: str,
    ledger: LedgerStore = Depends(get_ledger),
) -> RunDetail:
    row = ledger.get(run_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="run not found")
    return _detail(row)


@router.get("/runs/{run_id}/rows", response_model=RowsOut)
def get_rows(
    run_id: str,
    layer: Literal["raw", "curated"] = "curated",
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=1000),
    ledger: LedgerStore = Depends(get_ledger),
    store: ObjectStore = Depends(get_object_store),
) -> RowsOut:
    """Page through the snapshot a run produced, for review and export."""

    row = ledger.get(run_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="run not found")
    key = row["raw_snapshot_key"] if layer == "raw" else row["curated_snapshot_key"]
    frame = read_snapshot(store, key)
    page = frame.slice(offset, limit)
    return RowsOut(
        run_id=run_id,
        layer=layer,
        columns=frame.columns,
        rows=page.to_dicts(),
        offset=offset,
        limit=limit,
        total=frame.height,
    )
