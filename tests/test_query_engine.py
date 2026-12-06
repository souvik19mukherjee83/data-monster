from __future__ import annotations

import polars as pl
import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from data_monster.catalog import CatalogStore, build_catalog
from data_monster.core.snapshots import write_snapshot
from data_monster.query import (
    NoCatalogError,
    QueryRejected,
    execute_query,
    load_curated_session,
)


class MemoryStore:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def put(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        self.objects[key] = data
        return key

    def get(self, key: str) -> bytes:
        return self.objects[key]


def catalog_store() -> CatalogStore:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    catalog = CatalogStore(engine)
    catalog.ensure_schema()
    return catalog


def prepared_source() -> tuple[CatalogStore, MemoryStore, str]:
    store = MemoryStore()
    catalog = catalog_store()
    source_id = "src"

    customers = pl.DataFrame(
        {
            "customer_id": ["C1", "C2", "C3"],
            "country": ["CA", "US", "CA"],
            "signup_date": ["2024-01-01", "2024-02-01", "2024-03-01"],
        }
    )
    orders = pl.DataFrame(
        {
            "order_ref": ["O1", "O2", "O3", "O4"],
            "customer_id": ["C1", "C1", "C2", "C3"],
            "amount": [10.0, 15.0, 7.5, 20.0],
        }
    )

    for table, frame in {"customers": customers, "orders": orders}.items():
        snapshot = write_snapshot(frame, store, source_id=source_id, table=table, layer="curated")
        semantics = build_catalog(
            frame,
            source_id=source_id,
            table=table,
            snapshot_key=snapshot.key,
        )
        catalog.record(semantics)
    return catalog, store, source_id


def test_loads_latest_curated_tables_and_provenance() -> None:
    catalog, store, source_id = prepared_source()
    session = load_curated_session(source_id=source_id, catalog=catalog, store=store)

    assert set(session.tables) == {"customers", "orders"}
    info = {item.table: item for item in session.info()}
    assert info["orders"].columns == ["order_ref", "customer_id", "amount"]
    assert info["orders"].snapshot_key.startswith("curated/src/orders/")


def test_join_returns_rows_and_cites_both_snapshots() -> None:
    catalog, store, source_id = prepared_source()
    session = load_curated_session(source_id=source_id, catalog=catalog, store=store)

    result = execute_query(
        session,
        "SELECT c.country, SUM(o.amount) AS revenue FROM orders o "
        "JOIN customers c ON c.customer_id = o.customer_id "
        "GROUP BY c.country ORDER BY revenue DESC",
    )

    assert result.columns == ["country", "revenue"]
    assert result.rows[0] == {"country": "CA", "revenue": 45.0}
    assert {item.table for item in result.tables} == {"customers", "orders"}
    assert len(result.snapshot_keys) == 2
    assert not result.truncated


def test_result_is_truncated_to_max_rows() -> None:
    catalog, store, source_id = prepared_source()
    session = load_curated_session(source_id=source_id, catalog=catalog, store=store)

    result = execute_query(session, "SELECT * FROM orders ORDER BY order_ref", max_rows=2)

    assert result.row_count == 2
    assert result.truncated
    assert result.notes


def test_unsafe_query_never_reaches_duckdb() -> None:
    catalog, store, source_id = prepared_source()
    session = load_curated_session(source_id=source_id, catalog=catalog, store=store)

    with pytest.raises(QueryRejected):
        execute_query(session, "SELECT * FROM read_csv('C:/Windows/win.ini')")


def test_missing_catalog_is_reported() -> None:
    with pytest.raises(NoCatalogError):
        load_curated_session(source_id="missing", catalog=catalog_store(), store=MemoryStore())
