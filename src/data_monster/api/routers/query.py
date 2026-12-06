"""Run guarded read-only SQL over a source's curated snapshots."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status

from data_monster.api.deps import get_catalog, get_object_store
from data_monster.catalog import CatalogStore
from data_monster.core.objectstore import ObjectStore
from data_monster.query import (
    NoCatalogError,
    QueryRejected,
    QueryRequest,
    QueryResult,
    SessionTables,
    execute_query,
    load_curated_session,
)

router = APIRouter(tags=["query"])


@router.get("/sources/{source_id}/query/tables", response_model=SessionTables)
def query_tables(
    source_id: str,
    catalog: CatalogStore = Depends(get_catalog),
    store: ObjectStore = Depends(get_object_store),
) -> SessionTables:
    """List the curated tables a query may reference."""

    try:
        session = load_curated_session(source_id=source_id, catalog=catalog, store=store)
    except NoCatalogError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return SessionTables(source_id=source_id, tables=session.info())


@router.post("/sources/{source_id}/query", response_model=QueryResult)
def run_query(
    source_id: str,
    body: QueryRequest,
    catalog: CatalogStore = Depends(get_catalog),
    store: ObjectStore = Depends(get_object_store),
) -> QueryResult:
    """Execute one guarded SELECT against curated snapshots.

    The source database is never contacted. External file and network access
    is disabled inside the query engine, and the result carries the exact
    snapshot keys it read.
    """

    try:
        session = load_curated_session(source_id=source_id, catalog=catalog, store=store)
    except NoCatalogError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    try:
        return execute_query(session, body.sql, max_rows=body.max_rows)
    except QueryRejected as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
