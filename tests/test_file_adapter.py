from __future__ import annotations

from pathlib import Path

import polars as pl
import pytest
import xlsxwriter

from data_monster.connectors import open_source
from data_monster.connectors.base import UnsupportedSourceError
from data_monster.connectors.files import detect_header_row
from data_monster.connectors.models import ObjectKind, SourceKind
from data_monster.profiling import IssueKind, profile_adapter


def test_csv_adapter_profiles_messy_values(tmp_path: Path) -> None:
    path = tmp_path / "customers.csv"
    path.write_text(
        "customer name,email,status\n"
        "  Acme  ,ops@acme.example,active\n"
        "Beta Ltd,billing@beta.example,N/A\n"
        "Gamma,,unknown\n",
        encoding="utf-8",
    )

    with open_source(str(path)) as adapter:
        probe = adapter.probe()
        profile = profile_adapter(adapter, "customers")

    assert probe.source_kind is SourceKind.CSV
    assert profile.row_count == 3
    kinds = {issue.kind for issue in profile.issues}
    assert IssueKind.WHITESPACE in kinds
    assert IssueKind.SENTINEL_VALUES in kinds
    assert IssueKind.PII_EMAIL in kinds


def test_parquet_adapter_reads_schema(tmp_path: Path) -> None:
    path = tmp_path / "events.parquet"
    pl.DataFrame(
        {
            "event_id": [1, 2, 3],
            "occurred_at": ["2026-01-01", "2026-01-02", "2026-01-03"],
            "value": [1.5, 2.5, 3.5],
        }
    ).write_parquet(path)

    with open_source(str(path)) as adapter:
        tables = adapter.list_tables()
        sample = adapter.sample(tables[0].name)

    assert tables[0].kind is ObjectKind.FILE
    assert sample.height == 3
    assert [column.native_type for column in tables[0].columns] == ["Int64", "String", "Float64"]


def test_excel_detects_header_below_title_row(tmp_path: Path) -> None:
    path = tmp_path / "sales.xlsx"
    rows = [
        ["Q3 Sales Report", None, None],
        ["Customer Name", "Units", "Updated"],
        ["Acme", 19, "2026-01-02"],
        ["Beta", 5, "2026-01-03"],
        ["Gamma", 7, "2026-01-04"],
    ]
    workbook = xlsxwriter.Workbook(str(path))
    orders = workbook.add_worksheet("Orders")
    for row_index, row in enumerate(rows):
        for column_index, value in enumerate(row):
            if value is not None:
                orders.write(row_index, column_index, value)
    notes = workbook.add_worksheet("Notes")
    notes.write(0, 0, "note")
    notes.write(1, 0, "checked by hand")
    workbook.close()

    with open_source(str(path)) as adapter:
        probe = adapter.probe()
        tables = adapter.list_tables()
        orders_frame = adapter.sample("Orders")

    assert probe.source_kind is SourceKind.EXCEL
    assert {table.name for table in tables} == {"Orders", "Notes"}
    assert all(table.kind is ObjectKind.SHEET for table in tables)
    assert orders_frame.columns == ["Customer Name", "Units", "Updated"]
    assert orders_frame.height == 3
    assert orders_frame.schema["Units"] == pl.Int64


def test_header_detection_ignores_numeric_data() -> None:
    frame = pl.DataFrame({"a": [1, 2, 3], "b": [4, 5, 6]})
    assert detect_header_row(frame) is None


def test_unknown_suffix_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "notes.txt"
    path.write_text("hello", encoding="utf-8")
    with pytest.raises(UnsupportedSourceError):
        open_source(str(path))
