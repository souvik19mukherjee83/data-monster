from __future__ import annotations

import polars as pl

from data_monster.profiling import IssueKind, Severity, profile_frame


def messy_frame() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "email": ["a@example.com", "b@example.com", None, "c@example.com"],
            "name": [" Acme ", "Beta", "Gamma", "Beta "],
            "status": ["N/A", "N/A", "active", "N/A"],
            "amount": ["10.00", "20.50", "30.25", "20.50"],
            "constant": ["x", "x", "x", "x"],
            "note": ["", "ok", "ok", None],
        }
    )


def test_column_level_issues() -> None:
    profile = profile_frame(messy_frame(), "customers")
    by_column = {column.name: column for column in profile.columns}

    assert profile.row_count == 4
    assert profile.column_count == 6
    assert by_column["email"].null_count == 1
    assert by_column["email"].null_fraction == 0.25
    assert {issue.kind for issue in by_column["email"].issues} == {
        IssueKind.NULLS,
        IssueKind.PII_EMAIL,
    }
    assert {issue.kind for issue in by_column["name"].issues} == {IssueKind.WHITESPACE}
    assert {issue.kind for issue in by_column["status"].issues} == {IssueKind.SENTINEL_VALUES}
    assert {issue.kind for issue in by_column["constant"].issues} == {IssueKind.CONSTANT_COLUMN}
    assert {issue.kind for issue in by_column["note"].issues} == {
        IssueKind.EMPTY_STRINGS,
        IssueKind.NULLS,
    }


def test_numeric_text_is_escalated_when_pervasive() -> None:
    profile = profile_frame(messy_frame(), "customers")
    amount = next(column for column in profile.columns if column.name == "amount")

    assert amount.issues[0].kind is IssueKind.NUMERIC_TEXT
    assert amount.issues[0].count == 4
    assert amount.issues[0].severity is Severity.ERROR


def test_duplicate_rows_are_reported_once_at_table_level() -> None:
    frame = pl.DataFrame({"id": [1, 2, 2], "name": ["a", "b", "b"]})
    profile = profile_frame(frame, "dupes")

    duplicates = [issue for issue in profile.issues if issue.kind is IssueKind.DUPLICATE_ROWS]
    assert len(duplicates) == 1
    assert duplicates[0].count == 1
    assert profile.duplicate_rows == 1


def test_numeric_statistics_are_computed() -> None:
    frame = pl.DataFrame({"qty": [1, 2, 3, None]})
    profile = profile_frame(frame, "numbers")
    qty = profile.columns[0]

    assert qty.minimum == "1"
    assert qty.maximum == "3"
    assert qty.mean == 2.0
    assert qty.top_values == [("1", 1), ("2", 1), ("3", 1)]
