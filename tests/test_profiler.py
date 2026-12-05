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


def test_dates_stored_as_text_are_not_mistaken_for_phone_numbers() -> None:
    frame = pl.DataFrame(
        {
            "signup_date": ["2024-02-29", "20260511", "05/03/2024", "2024-13-45"],
            "phone": ["+1 (555) 010-2030", "555.010.2031", "5550102032", "n/a"],
        }
    )
    profile = profile_frame(frame, "people")
    by_column = {column.name: column for column in profile.columns}

    assert IssueKind.PII_PHONE not in {issue.kind for issue in by_column["signup_date"].issues}
    phones = [issue for issue in by_column["phone"].issues if issue.kind is IssueKind.PII_PHONE]
    assert len(phones) == 1
    assert phones[0].count == 3


def test_text_dates_and_case_variants_are_reported() -> None:
    frame = pl.DataFrame(
        {
            "signup": ["2024-03-05", "05/03/2024", "March 5, 2024", "2024-13-45"],
            "status": ["paid", "PAID", "Paid", "pending"],
        }
    )
    profile = profile_frame(frame, "mixed")
    by_column = {column.name: column for column in profile.columns}

    date_kinds = {issue.kind for issue in by_column["signup"].issues}
    assert IssueKind.DATE_TEXT in date_kinds
    assert IssueKind.NUMERIC_TEXT not in date_kinds

    status_issues = {issue.kind: issue for issue in by_column["status"].issues}
    casing = status_issues[IssueKind.INCONSISTENT_CASING]
    assert casing.count == 2
    assert casing.evidence == ["PAID", "Paid", "paid", "pending"]
