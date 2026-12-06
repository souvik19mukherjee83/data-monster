"""Source registration, probing, and table discovery."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status

from data_monster.api.deps import get_registry
from data_monster.api.schemas import SourceCreate, SourceList, SourceOut, TableList
from data_monster.connectors import AdapterError, open_source
from data_monster.core.metadata import SourceRecord, SourceRegistry

router = APIRouter(prefix="/sources", tags=["sources"])


def _record(registry: SourceRegistry, source_id: str) -> SourceRecord:
    record = registry.get(source_id)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="source not found")
    return record


def _public(record: SourceRecord) -> SourceOut:
    return SourceOut(**record.to_public())


@router.post("", response_model=SourceOut, status_code=status.HTTP_201_CREATED)
def create_source(
    body: SourceCreate,
    registry: SourceRegistry = Depends(get_registry),
) -> SourceOut:
    """Probe a source and remember it. Passwords are never returned."""

    location = body.location.strip()
    try:
        with open_source(location, schema=body.schema_name) as adapter:
            probe = adapter.probe()
    except AdapterError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    record = SourceRecord(
        name=body.name.strip(),
        kind=probe.source_kind.value,
        location=location,
        schema_name=body.schema_name,
        identity=probe.identity,
        server_version=probe.server_version,
        capabilities=probe.capabilities.model_dump(mode="json"),
    )
    return _public(registry.add(record))


@router.get("", response_model=SourceList)
def list_sources(registry: SourceRegistry = Depends(get_registry)) -> SourceList:
    return SourceList(sources=[_public(record) for record in registry.list()])


@router.get("/{source_id}", response_model=SourceOut)
def get_source(
    source_id: str,
    registry: SourceRegistry = Depends(get_registry),
) -> SourceOut:
    return _public(_record(registry, source_id))


@router.post("/{source_id}/probe", response_model=SourceOut)
def reprobe(
    source_id: str,
    registry: SourceRegistry = Depends(get_registry),
) -> SourceOut:
    record = _record(registry, source_id)
    try:
        with open_source(record.location, schema=record.schema_name) as adapter:
            probe = adapter.probe()
    except AdapterError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    record.kind = probe.source_kind.value
    record.identity = probe.identity
    record.server_version = probe.server_version
    record.capabilities = probe.capabilities.model_dump(mode="json")
    return _public(registry.add(record))


@router.delete("/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_source(
    source_id: str,
    registry: SourceRegistry = Depends(get_registry),
) -> None:
    """Forget a source. Snapshots and ledger entries are immutable and remain."""

    if not registry.remove(source_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="source not found")


@router.get("/{source_id}/tables", response_model=TableList)
def list_tables(
    source_id: str,
    registry: SourceRegistry = Depends(get_registry),
) -> TableList:
    record = _record(registry, source_id)
    try:
        with open_source(record.location, schema=record.schema_name) as adapter:
            tables = adapter.list_tables()
    except AdapterError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc
    return TableList(source_id=source_id, tables=tables)
