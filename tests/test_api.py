from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import polars as pl
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from data_monster.api.deps import get_catalog, get_ledger, get_object_store, get_registry
from data_monster.api.main import app
from data_monster.catalog import CatalogStore
from data_monster.cleaning import LedgerStore
from data_monster.core.metadata import SourceRegistry, mask_location


class MemoryStore:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def put(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        self.objects[key] = data
        return key

    def get(self, key: str) -> bytes:
        return self.objects[key]


@dataclass
class Api:
    client: TestClient
    csv_path: Path


def sqlite_engine():
    return create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )


@pytest.fixture
def api(tmp_path) -> Api:
    csv_path = tmp_path / "orders.csv"
    pl.DataFrame(
        {
            "order_id": ["O1", "O2", "O3", "O1", "O2"],
            "customer": [" Acme  Inc ", "Beta", "Gamma", "Acme  Inc", "Beta"],
            "status": ["PAID", "paid", "Paid ", "PAID", "paid"],
            "amount": ["$1,299.00", "42.50", "n/a", "1.299,00", "42.50"],
            "ordered_at": [
                "2024-03-05",
                "05/03/2024",
                "March 5, 2024",
                "2024-03-05",
                "05/03/2024",
            ],
        }
    ).write_csv(csv_path)

    registry = SourceRegistry(sqlite_engine())
    registry.ensure_schema()
    ledger = LedgerStore(sqlite_engine())
    ledger.ensure_schema()
    catalog = CatalogStore(sqlite_engine())
    catalog.ensure_schema()
    store = MemoryStore()

    app.dependency_overrides[get_registry] = lambda: registry
    app.dependency_overrides[get_ledger] = lambda: ledger
    app.dependency_overrides[get_catalog] = lambda: catalog
    app.dependency_overrides[get_object_store] = lambda: store
    with TestClient(app) as client:
        yield Api(client=client, csv_path=csv_path)
    app.dependency_overrides.clear()


def register(api: Api) -> dict:
    response = api.client.post(
        "/sources",
        json={"name": "Orders export", "location": str(api.csv_path)},
    )
    assert response.status_code == 201, response.text
    return response.json()


def table_for(api: Api, source_id: str) -> str:
    tables = api.client.get(f"/sources/{source_id}/tables").json()["tables"]
    return tables[0]["name"]


def test_mask_location_hides_credentials() -> None:
    masked = mask_location("postgresql://alice:s3cret@db:5432/sales?password=other")
    assert "s3cret" not in masked
    assert "other" not in masked
    assert masked.startswith("postgresql://alice:***@db:5432/sales")


def test_source_lifecycle_and_tables(api: Api) -> None:
    source = register(api)
    assert source["kind"] == "csv"
    assert source["location"] == str(api.csv_path)

    listing = api.client.get("/sources").json()["sources"]
    assert [item["id"] for item in listing] == [source["id"]]

    tables = api.client.get(f"/sources/{source['id']}/tables").json()["tables"]
    assert len(tables) == 1
    assert {column["name"] for column in tables[0]["columns"]} >= {"amount", "ordered_at"}

    assert api.client.post(f"/sources/{source['id']}/probe").status_code == 200
    assert api.client.delete(f"/sources/{source['id']}").status_code == 204
    assert api.client.get(f"/sources/{source['id']}").status_code == 404


def test_invalid_source_is_rejected(api: Api) -> None:
    response = api.client.post(
        "/sources", json={"name": "nope", "location": "http://example.com/x"}
    )
    assert response.status_code == 400


def test_profile_plan_and_clean_run(api: Api) -> None:
    source = register(api)
    table = table_for(api, source["id"])

    profile = api.client.get(f"/sources/{source['id']}/tables/{table}/profile").json()
    assert profile["sample_rows"] == 5
    kinds = {issue["kind"] for issue in profile["issues"]}
    assert {"numeric_text", "whitespace", "duplicate_rows"} <= kinds

    plan = api.client.post(f"/sources/{source['id']}/tables/{table}/plan").json()
    action_ids = {action["id"] for action in plan["plan"]["actions"]}
    assert action_ids
    assert set(plan["pending_approval"]) <= action_ids

    response = api.client.post(
        f"/sources/{source['id']}/tables/{table}/runs",
        json={"approved": plan["pending_approval"], "actor": "test"},
    )
    assert response.status_code == 201, response.text
    created = response.json()
    assert created["run"]["status"] == "complete"
    assert created["run"]["rows_after"] < created["run"]["rows_before"]
    assert created["plan"]["table"] == table

    run_id = created["run"]["id"]
    runs = api.client.get(f"/runs?source_id={source['id']}").json()["runs"]
    assert runs[0]["id"] == run_id
    assert api.client.get(f"/runs/{run_id}").json()["actor"] == "test"

    rows = api.client.get(f"/runs/{run_id}/rows?layer=curated&limit=10").json()
    assert rows["total"] == created["run"]["rows_after"]
    assert len(rows["rows"]) == rows["total"]

    raw = api.client.get(f"/runs/{run_id}/rows?layer=raw").json()
    assert raw["total"] == created["run"]["rows_before"]


def test_unknown_approval_id_is_rejected(api: Api) -> None:
    source = register(api)
    table = table_for(api, source["id"])
    response = api.client.post(
        f"/sources/{source['id']}/tables/{table}/runs",
        json={"approved": ["not-an-action"]},
    )
    assert response.status_code == 400
    assert "not in plan" in response.json()["detail"]


def test_catalog_is_built_from_the_curated_snapshot(api: Api) -> None:
    source = register(api)
    table = table_for(api, source["id"])
    plan = api.client.post(f"/sources/{source['id']}/tables/{table}/plan").json()
    created = api.client.post(
        f"/sources/{source['id']}/tables/{table}/runs",
        json={"approved": plan["pending_approval"]},
    ).json()
    run_id = created["run"]["id"]

    response = api.client.post(f"/runs/{run_id}/catalog")
    assert response.status_code == 201, response.text
    entry = response.json()
    types = {column["name"]: column["semantic_type"] for column in entry["columns"]}
    assert types["amount"] == "currency"
    assert types["ordered_at"] == "date"
    assert entry["snapshot_key"] == created["run"]["curated_snapshot_key"]

    again = api.client.post(f"/runs/{run_id}/catalog").json()
    assert again["id"] == entry["id"]
    assert again["version"] == 1

    fetched = api.client.get(f"/catalog/{entry['id']}").json()
    assert fetched["id"] == entry["id"]
    listed = api.client.get(f"/catalog?source_id={source['id']}").json()["entries"]
    assert [item["id"] for item in listed] == [entry["id"]]
    by_source = api.client.get(f"/sources/{source['id']}/catalog").json()["entries"]
    assert [item["id"] for item in by_source] == [entry["id"]]


def test_query_engine_reads_only_curated_snapshots(api: Api) -> None:
    source = register(api)
    table = table_for(api, source["id"])
    plan = api.client.post(f"/sources/{source['id']}/tables/{table}/plan").json()
    created = api.client.post(
        f"/sources/{source['id']}/tables/{table}/runs",
        json={"approved": plan["pending_approval"]},
    ).json()
    api.client.post(f"/runs/{created['run']['id']}/catalog")

    tables = api.client.get(f"/sources/{source['id']}/query/tables")
    assert tables.status_code == 200, tables.text
    listed = tables.json()["tables"]
    assert [item["table"] for item in listed] == [table]
    assert listed[0]["snapshot_key"] == created["run"]["curated_snapshot_key"]

    response = api.client.post(
        f"/sources/{source['id']}/query",
        json={"sql": f'SELECT COUNT(*) AS n FROM "{table}"'},
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["rows"][0]["n"] == created["run"]["rows_after"]
    assert result["tables"][0]["snapshot_key"] == created["run"]["curated_snapshot_key"]

    rejected = api.client.post(
        f"/sources/{source['id']}/query",
        json={"sql": "DELETE FROM orders"},
    )
    assert rejected.status_code == 400


def test_query_requires_a_catalog(api: Api) -> None:
    response = api.client.get("/sources/unknown/query/tables")
    assert response.status_code == 404


def test_missing_run_returns_404(api: Api) -> None:
    assert api.client.get("/runs/does-not-exist").status_code == 404
    assert api.client.post("/runs/does-not-exist/catalog").status_code == 404
