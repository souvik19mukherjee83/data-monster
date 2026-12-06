"""Semantic catalog endpoints: build from a run, read versions."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status

from data_monster.api.deps import get_catalog, get_ledger, get_object_store
from data_monster.api.schemas import CatalogEntryOut, CatalogList
from data_monster.catalog import CatalogStore, CatalogVersion, build_catalog
from data_monster.cleaning import LedgerStore
from data_monster.core.objectstore import ObjectStore
from data_monster.core.snapshots import read_snapshot

router = APIRouter(tags=["catalog"])


def _out(entry: CatalogVersion) -> CatalogEntryOut:
    return CatalogEntryOut(**entry.to_public())


@router.post(
    "/runs/{run_id}/catalog",
    response_model=CatalogEntryOut,
    status_code=status.HTTP_201_CREATED,
)
def catalog_run(
    run_id: str,
    ledger: LedgerStore = Depends(get_ledger),
    store: ObjectStore = Depends(get_object_store),
    catalog: CatalogStore = Depends(get_catalog),
) -> CatalogEntryOut:
    """Interpret the curated snapshot of a run and store a new catalog version.

    Building the same snapshot twice returns the existing version instead of
    creating a duplicate.
    """

    run = ledger.get(run_id)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="run not found")

    frame = read_snapshot(store, run["curated_snapshot_key"])
    semantics = build_catalog(
        frame,
        source_id=run["source_id"],
        table=run["table_name"],
        snapshot_key=run["curated_snapshot_key"],
    )
    return _out(catalog.record(semantics))


@router.get("/catalog", response_model=CatalogList)
def list_catalog(
    source_id: str = Query(min_length=1),
    table: str | None = None,
    catalog: CatalogStore = Depends(get_catalog),
) -> CatalogList:
    return CatalogList(entries=[_out(entry) for entry in catalog.latest(source_id, table)])


@router.get("/catalog/{catalog_id}", response_model=CatalogEntryOut)
def get_catalog_entry(
    catalog_id: str,
    catalog: CatalogStore = Depends(get_catalog),
) -> CatalogEntryOut:
    entry = catalog.get(catalog_id)
    if entry is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="catalog entry not found")
    return _out(entry)


@router.get("/sources/{source_id}/catalog", response_model=CatalogList)
def source_catalog(
    source_id: str,
    table: str | None = None,
    catalog: CatalogStore = Depends(get_catalog),
) -> CatalogList:
    return CatalogList(entries=[_out(entry) for entry in catalog.latest(source_id, table)])
