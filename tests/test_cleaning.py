from __future__ import annotations

from datetime import date, datetime

import polars as pl
import pytest

from data_monster.cleaning import (
    ActionKind,
    CleaningAction,
    OutcomeStatus,
    RiskLevel,
    apply_action,
    apply_plan,
    plan_cleaning,
)
from data_monster.profiling import profile_frame


def messy_frame() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "customer_id": ["C1", "C2", "C3", "C1", "C2"],
            "name": [" Acme  Inc ", "Beta", "Gamma", "Acme  Inc", "Beta"],
            "status": ["PAID", "paid", "Paid ", "N/A", "paid"],
            "amount": ["$1,299.00", "42.50", "n/a", "1.299,00", "42.50"],
            "signup": ["2024-03-05", "05/03/2024", "March 5, 2024", "2024-13-45", "05/03/2024"],
            "note": ["", "ok", "ok", "", "ok"],
        }
    )


def test_plan_maps_issues_to_actions_in_a_safe_order() -> None:
    frame = messy_frame()
    plan = plan_cleaning(profile_frame(frame, "orders"), frame)
    pairs = [(action.kind, action.column) for action in plan.actions]

    assert pairs.index((ActionKind.TRIM_WHITESPACE, "name")) < pairs.index(
        (ActionKind.DEDUPLICATE_ROWS, None)
    )
    assert (ActionKind.EMPTY_TO_NULL, "note") in pairs
    assert (ActionKind.SENTINEL_TO_NULL, "status") in pairs
    assert (ActionKind.NORMALIZE_CASE, "status") in pairs
    assert (ActionKind.STRIP_CURRENCY, "amount") in pairs
    assert (ActionKind.PARSE_DATE, "signup") in pairs
    assert len({action.id for action in plan.actions}) == len(plan.actions)


def test_risky_actions_need_approval() -> None:
    frame = messy_frame()
    plan = plan_cleaning(profile_frame(frame, "orders"), frame)

    pending = {action.id: action.risk for action in plan.pending_approval()}

    assert pending == {
        "cast_numeric:amount": RiskLevel.MEDIUM,
        "parse_date:signup": RiskLevel.MEDIUM,
        "deduplicate_rows:all": RiskLevel.HIGH,
    }


def test_unapproved_risky_actions_are_deferred_not_applied() -> None:
    frame = messy_frame()
    plan = plan_cleaning(profile_frame(frame, "orders"), frame)

    result = apply_plan(frame, plan)

    assert set(result.awaiting_approval) == {
        "cast_numeric:amount",
        "parse_date:signup",
        "deduplicate_rows:all",
    }
    assert result.applied_ids
    assert result.frame.height == frame.height
    assert result.frame["amount"].dtype == pl.Utf8
    assert result.frame["signup"].dtype == pl.Utf8
    assert result.frame["status"].to_list() == ["paid", "paid", "paid", None, "paid"]
    assert result.frame["note"].to_list() == [None, "ok", "ok", None, "ok"]


def test_approved_plan_cleans_and_reduces_rows() -> None:
    frame = messy_frame()
    plan = plan_cleaning(profile_frame(frame, "orders"), frame)
    approved = {action.id for action in plan.pending_approval()}

    result = apply_plan(frame, plan, approved=approved)

    assert result.failed == []
    assert result.frame.height == 4
    assert result.frame["amount"].to_list() == [1299.0, 42.5, None, 1299.0]
    assert result.frame["signup"].to_list() == [
        date(2024, 3, 5),
        date(2024, 3, 5),
        date(2024, 3, 5),
        None,
    ]
    assert result.frame["name"].to_list() == ["Acme Inc", "Beta", "Gamma", "Acme Inc"]
    assert result.frame.schema["amount"] == pl.Float64
    assert result.frame.schema["signup"] == pl.Date


def test_low_risk_actions_are_idempotent() -> None:
    frame = messy_frame()
    plan = plan_cleaning(profile_frame(frame, "orders"), frame)
    action = plan.action("trim_whitespace:name")

    once, first = apply_action(frame, action)
    twice, second = apply_action(once, action)

    assert first.values_changed == 2
    assert second.values_changed == 0
    assert once.equals(twice)


def test_cast_numeric_counts_values_it_cannot_parse() -> None:
    frame = pl.DataFrame({"v": ["1.00", "oops", None]})
    action = CleaningAction(id="cast_numeric:v", kind=ActionKind.CAST_NUMERIC, column="v")

    cleaned, outcome = apply_action(frame, action)

    assert cleaned["v"].to_list() == [1.0, None, None]
    assert outcome.status is OutcomeStatus.APPLIED
    assert outcome.failed_values == 1
    assert outcome.values_changed == 1


def test_drop_column_removes_the_column() -> None:
    frame = pl.DataFrame({"id": [1, 2], "constant": ["x", "x"]})
    action = CleaningAction(
        id="drop_column:constant", kind=ActionKind.DROP_COLUMN, column="constant"
    )

    cleaned, outcome = apply_action(frame, action)

    assert cleaned.columns == ["id"]
    assert outcome.values_changed == 2


def test_unknown_approval_is_rejected() -> None:
    frame = messy_frame()
    plan = plan_cleaning(profile_frame(frame, "orders"), frame)

    with pytest.raises(ValueError, match="not in plan"):
        apply_plan(frame, plan, approved={"not-a-real-action"})


def test_datetime_columns_keep_their_time_of_day() -> None:
    frame = pl.DataFrame(
        {
            "ordered_at": [
                "2026-02-05 10:30:00",
                "06/02/2026 11:00",
                "2026-02-07 09:15:00",
                "2026-02-08 12:00:00",
                "bad",
            ]
        }
    )
    plan = plan_cleaning(profile_frame(frame, "orders"), frame)

    cleaned, outcome = apply_action(frame, plan.action("parse_date:ordered_at"))

    assert cleaned.schema["ordered_at"] == pl.Datetime("us")
    assert cleaned["ordered_at"].to_list() == [
        datetime(2026, 2, 5, 10, 30),
        datetime(2026, 2, 6, 11, 0),
        datetime(2026, 2, 7, 9, 15),
        datetime(2026, 2, 8, 12, 0),
        None,
    ]
    assert outcome.failed_values == 1


def test_compact_dates_are_parsed_when_the_column_has_other_dates() -> None:
    frame = pl.DataFrame(
        {"ordered_at": ["2026-02-05", "20260206", "2026-02-07", "20260208", "bad"]}
    )
    plan = plan_cleaning(profile_frame(frame, "orders"), frame)
    action = plan.action("parse_date:ordered_at")

    cleaned, outcome = apply_action(frame, action)

    assert action.params["allow_compact"] is True
    assert cleaned["ordered_at"].to_list() == [
        date(2026, 2, 5),
        date(2026, 2, 6),
        date(2026, 2, 7),
        date(2026, 2, 8),
        None,
    ]
    assert outcome.failed_values == 1


def test_pii_columns_are_flagged_but_never_cleaned_automatically() -> None:
    frame = pl.DataFrame({"email": ["a@example.com", "b@example.com", None]})
    plan = plan_cleaning(profile_frame(frame, "contacts"), frame)

    assert any("mask" in note for note in plan.notes)
    assert all(action.column != "email" for action in plan.actions)
