from __future__ import annotations

import polars as pl
import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from data_monster.cleaning import (
    CleaningRun,
    CleaningRunStatus,
    LedgerStore,
    draft_plan,
    run_cleaning,
)
from data_monster.core.snapshots import read_snapshot, source_id_for, write_snapshot


class MemoryStore:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def put(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        self.objects[key] = data
        return key

    def get(self, key: str) -> bytes:
        return self.objects[key]


def messy_frame() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "customer_id": ["C1", "C2", "C3", "C1", "C2"],
            "name": [" Acme  Inc ", "Beta", "Gamma", "Acme  Inc", "Beta"],
            "status": ["PAID", "paid", "Paid ", "N/A", "paid"],
            "amount": ["$1,299.00", "42.50", "n/a", "1.299,00", "42.50"],
            "signup": ["2024-03-05", "05/03/2024", "March 5, 2024", "2024-13-45", "05/03/2024"],
        }
    )


def memory_ledger() -> LedgerStore:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    ledger = LedgerStore(engine)
    ledger.ensure_schema()
    return ledger


def test_snapshot_keys_are_content_addressed() -> None:
    store = MemoryStore()
    frame = messy_frame()

    first = write_snapshot(frame, store, source_id="src", table="orders", layer="raw")
    again = write_snapshot(frame, store, source_id="src", table="orders", layer="raw")
    other = write_snapshot(frame.head(2), store, source_id="src", table="orders", layer="raw")

    assert first.key == again.key
    assert first.sha256 == again.sha256
    assert other.key != first.key
    assert set(store.objects) == {first.key, other.key}


def test_snapshot_round_trip_preserves_the_frame() -> None:
    store = MemoryStore()
    frame = messy_frame()
    ref = write_snapshot(frame, store, source_id="src", table="orders", layer="curated")

    restored = read_snapshot(store, ref.key)

    assert restored.equals(frame)
    assert ref.row_count == frame.height
    assert ref.column_count == frame.width


def test_snapshot_rejects_unknown_layers() -> None:
    with pytest.raises(ValueError, match="unknown snapshot layer"):
        write_snapshot(messy_frame(), MemoryStore(), source_id="src", table="t", layer="staging")


def test_source_id_is_stable_and_short() -> None:
    assert source_id_for("postgresql://example/db") == source_id_for("postgresql://example/db")
    assert len(source_id_for("postgresql://example/db")) == 16
    assert source_id_for("postgresql://example/db") != source_id_for("postgresql://example/other")


def test_ledger_round_trips_a_run() -> None:
    ledger = memory_ledger()
    run = CleaningRun(
        source_id="src",
        table="orders",
        status=CleaningRunStatus.PARTIAL,
        actor="tester",
        plan={"actions": []},
        approved=["trim_whitespace:name"],
        outcomes=[{"action_id": "trim_whitespace:name", "status": "applied"}],
        validation={"issues_before": ["whitespace"], "issues_after": []},
        raw_snapshot_key="raw/a.parquet",
        curated_snapshot_key="curated/a.parquet",
        rows_before=5,
        rows_after=5,
    )

    run_id = ledger.record(run)
    stored = ledger.get(run_id)

    assert stored is not None
    assert stored["status"] == "partial"
    assert stored["approved"] == ["trim_whitespace:name"]
    assert stored["validation"]["issues_before"] == ["whitespace"]
    assert stored["rows_before"] == 5


def test_complete_run_records_snapshots_and_validation() -> None:
    store = MemoryStore()
    ledger = memory_ledger()
    frame = messy_frame()
    plan = draft_plan(frame, "orders")
    approved = {action.id for action in plan.pending_approval()}

    outcome = run_cleaning(
        frame,
        table="orders",
        source_id="src",
        store=store,
        ledger=ledger,
        plan=plan,
        approved=approved,
        actor="tester",
    )

    stored = ledger.get(outcome.run.id)
    assert stored is not None
    assert stored["status"] == "complete"
    assert stored["actor"] == "tester"
    assert stored["rows_after"] == outcome.result.frame.height
    assert stored["rows_after"] < stored["rows_before"]
    assert "duplicate_rows" not in stored["validation"]["issues_after"]
    assert read_snapshot(store, stored["raw_snapshot_key"]).equals(frame)
    assert read_snapshot(store, stored["curated_snapshot_key"]).equals(outcome.result.frame)


def test_unapproved_run_is_recorded_as_partial() -> None:
    store = MemoryStore()
    ledger = memory_ledger()
    frame = messy_frame()

    outcome = run_cleaning(
        frame,
        table="orders",
        source_id="src",
        store=store,
        ledger=ledger,
    )

    assert outcome.run.status is CleaningRunStatus.PARTIAL
    assert outcome.result.awaiting_approval
    assert ledger.get(outcome.run.id)["status"] == "partial"


def test_raw_snapshot_key_is_reused_for_identical_input() -> None:
    store = MemoryStore()
    ledger = memory_ledger()
    frame = messy_frame()

    first = run_cleaning(frame, table="orders", source_id="src", store=store, ledger=ledger)
    second = run_cleaning(frame, table="orders", source_id="src", store=store, ledger=ledger)

    assert first.raw.key == second.raw.key
    assert len(ledger.history("src", "orders")) == 2


def test_plan_for_another_table_is_rejected() -> None:
    plan = draft_plan(messy_frame(), "customers")

    with pytest.raises(ValueError, match="not 'orders'"):
        run_cleaning(
            messy_frame(),
            table="orders",
            source_id="src",
            store=MemoryStore(),
            ledger=memory_ledger(),
            plan=plan,
        )
