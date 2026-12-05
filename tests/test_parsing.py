from __future__ import annotations

from datetime import date, datetime

import pytest

from data_monster.core.parsing import (
    detect_decimal_separator,
    normalize_space,
    parse_date,
    parse_decimal,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("42.50", 42.5),
        (" 42.5 ", 42.5),
        ("$1,299.00", 1299.0),
        ("1.299,00", 1299.0),
        ("1,299", 1299.0),
        ("12,5", 12.5),
        ("1.299", 1.299),
        ("-15.00", -15.0),
        ("(1,234.50)", -1234.5),
        ("$0.00", 0.0),
        ("1e5", 100000.0),
        ("USD 12.50", 12.5),
        ("12.50 EUR", 12.5),
        ("n/a", None),
        ("C003", None),
        ("", None),
        ("   ", None),
        ("-", None),
    ],
)
def test_parse_decimal(raw: str, expected: float | None) -> None:
    assert parse_decimal(raw) == expected


def test_decimal_separator_is_inferred_from_the_column() -> None:
    assert detect_decimal_separator(["1,299.00", "42.50", "7.25", "10.00"]) == (".", False)
    assert detect_decimal_separator(["1299,00", "42,50", "7,25", "10,00"]) == (",", False)
    assert detect_decimal_separator(["42", "17", "9"]) == (".", False)


def test_mixed_decimal_conventions_are_flagged() -> None:
    separator, ambiguous = detect_decimal_separator(
        ["1,299.00", "42.50", "7.25", "1299,00", "42,50"]
    )

    assert separator == "."
    assert ambiguous is True


def test_parse_date_reports_ambiguous_day_and_month() -> None:
    result = parse_date("05/03/2024")

    assert result.value == date(2024, 3, 5)
    assert result.ambiguous is True


def test_parse_date_respects_explicit_day_first_choice() -> None:
    result = parse_date("05/03/2024", day_first=False)

    assert result.value == date(2024, 5, 3)
    assert result.ambiguous is False


def test_parse_date_keeps_time_of_day() -> None:
    result = parse_date("2026-02-05 10:30:00")

    assert result.value == datetime(2026, 2, 5, 10, 30)
    assert result.ambiguous is False


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("2024-03-05", date(2024, 3, 5)),
        (" 2024-03-05 ", date(2024, 3, 5)),
        ("March 5, 2024", date(2024, 3, 5)),
        ("5 March 2024", date(2024, 3, 5)),
        ("2024/03/05", date(2024, 3, 5)),
    ],
)
def test_parse_date_accepts_common_formats(raw: str, expected: date) -> None:
    result = parse_date(raw)

    assert result.value == expected
    assert result.ambiguous is False


@pytest.mark.parametrize("raw", ["2024-13-45", "31/02/2024", "not a date", "", None])
def test_parse_date_rejects_invalid_values(raw: str | None) -> None:
    assert parse_date(raw).value is None


def test_normalize_space_collapses_runs() -> None:
    assert normalize_space("  Acme \t  Inc \n") == "Acme Inc"
