from __future__ import annotations

import polars as pl
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from data_monster.catalog import CatalogStore, build_catalog


def store() -> CatalogStore:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    catalog = CatalogStore(engine)
    catalog.ensure_schema()
    return catalog


def frame() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "order_id": ["O1", "O2", "O3"],
            "amount": [10.0, 20.0, 30.0],
            "email": ["a@example.com", "b@example.com", "c@example.com"],
        }
    )


def entry(catalog_key: str):
    data = frame()
    return build_catalog(
        data,
        source_id="src",
        table="orders",
        snapshot_key=catalog_key,
    )


def test_catalog_round_trip() -> None:
    catalog = store()
    stored = catalog.record(entry("curated/a.parquet"))

    assert stored.version == 1
    reloaded = catalog.get(stored.id)
    assert reloaded is not None
    assert reloaded.payload["primary_key"] == "order_id"
    assert reloaded.payload["columns"][1]["semantic_type"] == "currency"


def test_same_snapshot_is_not_duplicated() -> None:
    catalog = store()
    first = catalog.record(entry("curated/a.parquet"))
    again = catalog.record(entry("curated/a.parquet"))

    assert again.id == first.id
    assert again.version == 1
    assert len(catalog.history("src", "orders")) == 1


def test_new_snapshot_increments_version_and_latest_wins() -> None:
    catalog = store()
    first = catalog.record(entry("curated/a.parquet"))
    second = catalog.record(entry("curated/b.parquet"))

    assert second.version == first.version + 1
    latest = catalog.latest("src", "orders")
    assert [item.id for item in latest] == [second.id]
    assert {item.id for item in catalog.history("src", "orders")} == {first.id, second.id}


def test_classifier_change_yields_a_new_version_for_the_same_snapshot() -> None:
    catalog = store()
    first = catalog.record(entry("curated/a.parquet"))
    reinterpreted = entry("curated/a.parquet").model_copy(
        update={"classifier_version": f"{first.classifier_version}-next"}
    )
    second = catalog.record(reinterpreted)

    assert second.id != first.id
    assert second.version == first.version + 1
    assert second.classifier_version == f"{first.classifier_version}-next"
    assert [item.id for item in catalog.latest("src", "orders")] == [second.id]
