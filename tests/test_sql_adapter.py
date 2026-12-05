from __future__ import annotations

from pathlib import Path

import pytest
import sqlalchemy as sa

from data_monster.connectors import open_source
from data_monster.connectors.models import SourceKind
from data_monster.profiling import IssueKind, profile_adapter


@pytest.fixture()
def messy_db(tmp_path: Path) -> Path:
    path = tmp_path / "demo.db"
    engine = sa.create_engine(f"sqlite:///{path.as_posix()}")
    with engine.begin() as connection:
        connection.execute(
            sa.text(
                """
                CREATE TABLE orders (
                    id INTEGER PRIMARY KEY,
                    customer TEXT NOT NULL,
                    amount TEXT,
                    updated_at DATETIME
                )
                """
            )
        )
        connection.execute(
            sa.text(
                """
                INSERT INTO orders (id, customer, amount, updated_at) VALUES
                    (1, '  Acme Corp  ', '19.99', '2026-01-01 10:00:00'),
                    (2, 'Beta Ltd', '5.00', '2026-01-02 11:30:00'),
                    (3, 'Gamma', NULL, '2026-01-03 09:15:00')
                """
            )
        )
    engine.dispose()
    return path


def test_probe_reports_capabilities(messy_db: Path) -> None:
    with open_source(f"sqlite:///{messy_db.as_posix()}") as adapter:
        probe = adapter.probe()

    assert probe.source_kind is SourceKind.SQLITE
    assert probe.capabilities.cdc is False
    assert probe.capabilities.exact_row_count is True
    assert probe.capabilities.sampling is True
    assert any(column.endswith("updated_at") for column in probe.capabilities.watermark_columns)
    assert probe.server_version


def test_lists_tables_and_columns(messy_db: Path) -> None:
    with open_source(f"sqlite:///{messy_db.as_posix()}") as adapter:
        tables = adapter.list_tables()

    assert [table.name for table in tables] == ["orders"]
    orders = tables[0]
    assert [column.name for column in orders.columns] == [
        "id",
        "customer",
        "amount",
        "updated_at",
    ]
    assert orders.row_count == 3


def test_samples_and_counts(messy_db: Path) -> None:
    with open_source(f"sqlite:///{messy_db.as_posix()}") as adapter:
        sample = adapter.sample("orders", limit=2)
        total = adapter.row_count("orders")

    assert sample.height == 2
    assert set(sample.columns) == {"id", "customer", "amount", "updated_at"}
    assert total == 3


def test_profile_finds_cleaning_issues(messy_db: Path) -> None:
    with open_source(f"sqlite:///{messy_db.as_posix()}") as adapter:
        profile = profile_adapter(adapter, "orders")

    assert profile.row_count == 3
    kinds = {issue.kind for issue in profile.issues}
    assert IssueKind.WHITESPACE in kinds
    assert IssueKind.NUMERIC_TEXT in kinds

    customer = next(column for column in profile.columns if column.name == "customer")
    assert customer.issues[0].evidence
