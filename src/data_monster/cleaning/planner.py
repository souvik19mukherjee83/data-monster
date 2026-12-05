"""Turn a profile into a reviewable, ordered cleaning plan.

The planner is rule-based on purpose: the same profile always yields the same
plan, and every proposal cites the issue and count that motivated it. Risky
actions (type changes, row removal, column removal) are marked for approval.
"""

from __future__ import annotations

from typing import Any

import polars as pl

from data_monster.cleaning.models import (
    ActionKind,
    CleaningAction,
    CleaningPlan,
    RiskLevel,
)
from data_monster.core.parsing import (
    COMPACT_DATE,
    DATE_LIKE,
    detect_decimal_separator,
    parse_date,
)
from data_monster.profiling.models import (
    ColumnProfile,
    DataIssue,
    IssueKind,
    TableProfile,
)

#: Placeholders the planner always treats as missing, in addition to whatever
#: the profiler observed in this particular column.
DEFAULT_NULL_TOKENS = ("N/A", "NA", "NULL", "NONE", "NIL", "NAN", "UNKNOWN", "?", "#N/A", "-", "--")
DATE_MIN_FRACTION = 0.80
NUMERIC_MIN_FRACTION = 0.50
CURRENCY_SYMBOL = r"[$€£¥]"


def _action(
    kind: ActionKind,
    *,
    column: str | None,
    risk: RiskLevel,
    reason: str,
    issue: IssueKind | None = None,
    params: dict[str, Any] | None = None,
) -> CleaningAction:
    suffix = column or "all"
    return CleaningAction(
        id=f"{kind}:{suffix}",
        kind=kind,
        column=column,
        params=params or {},
        reason=reason,
        risk=risk,
        issue=issue,
    )


def _issues_by_kind(column: ColumnProfile) -> dict[IssueKind, DataIssue]:
    return {issue.kind: issue for issue in column.issues}


def _date_ambiguity(series: pl.Series) -> int:
    ambiguous = 0
    for value in series.to_list():
        if value and DATE_LIKE.match(value.strip()) and parse_date(value).ambiguous:
            ambiguous += 1
    return ambiguous


def _uses_compact_dates(series: pl.Series) -> bool:
    has_explicit = False
    has_compact = False
    for value in series.to_list():
        if not value:
            continue
        text = value.strip()
        if COMPACT_DATE.fullmatch(text):
            has_compact = True
        elif DATE_LIKE.match(text):
            has_explicit = True
    return has_explicit and has_compact


def _numeric_actions(
    column: ColumnProfile,
    series: pl.Series,
    issue: DataIssue,
    notes: list[str],
) -> list[CleaningAction]:
    if (issue.fraction or 0.0) < NUMERIC_MIN_FRACTION:
        note = (
            f"column '{column.name}' holds numbers in only "
            f"{issue.fraction or 0.0:.0%} of values; not cast automatically"
        )
        if note not in notes:
            notes.append(note)
        return []

    actions: list[CleaningAction] = []
    values = [value for value in series.to_list() if value is not None]
    has_symbols = (
        bool(series.str.contains(CURRENCY_SYMBOL).any()) if series.dtype == pl.Utf8 else False
    )
    if has_symbols:
        actions.append(
            _action(
                ActionKind.STRIP_CURRENCY,
                column=column.name,
                risk=RiskLevel.LOW,
                issue=IssueKind.NUMERIC_TEXT,
                reason="numbers carry currency symbols or separators",
            )
        )

    separator, ambiguous = detect_decimal_separator(values)
    if ambiguous:
        note = (
            f"column '{column.name}' mixes decimal conventions; "
            "the cast is proposed with the majority convention"
        )
        if note not in notes:
            notes.append(note)

    reason = f"{issue.count} values are numbers stored as text"
    if separator == ",":
        reason += " (decimal comma detected)"
    actions.append(
        _action(
            ActionKind.CAST_NUMERIC,
            column=column.name,
            risk=RiskLevel.MEDIUM,
            issue=IssueKind.NUMERIC_TEXT,
            reason=reason,
            params={"decimal_separator": separator},
        )
    )
    return actions


def _column_actions(
    column: ColumnProfile,
    series: pl.Series,
    notes: list[str],
) -> list[CleaningAction]:
    issues = _issues_by_kind(column)
    actions: list[CleaningAction] = []

    if IssueKind.WHITESPACE in issues:
        issue = issues[IssueKind.WHITESPACE]
        actions.append(
            _action(
                ActionKind.TRIM_WHITESPACE,
                column=column.name,
                risk=RiskLevel.LOW,
                issue=IssueKind.WHITESPACE,
                reason=f"{issue.count} values carry stray whitespace",
            )
        )

    if IssueKind.EMPTY_STRINGS in issues:
        issue = issues[IssueKind.EMPTY_STRINGS]
        actions.append(
            _action(
                ActionKind.EMPTY_TO_NULL,
                column=column.name,
                risk=RiskLevel.LOW,
                issue=IssueKind.EMPTY_STRINGS,
                reason=f"{issue.count} empty strings mean missing values",
            )
        )

    if IssueKind.SENTINEL_VALUES in issues:
        issue = issues[IssueKind.SENTINEL_VALUES]
        observed = [token for token in issue.evidence if token]
        tokens = sorted({token.upper() for token in (*DEFAULT_NULL_TOKENS, *observed)})
        actions.append(
            _action(
                ActionKind.SENTINEL_TO_NULL,
                column=column.name,
                risk=RiskLevel.LOW,
                issue=IssueKind.SENTINEL_VALUES,
                reason=f"{issue.count} placeholder spellings mean missing values",
                params={"tokens": tokens},
            )
        )

    if IssueKind.INCONSISTENT_CASING in issues:
        issue = issues[IssueKind.INCONSISTENT_CASING]
        actions.append(
            _action(
                ActionKind.NORMALIZE_CASE,
                column=column.name,
                risk=RiskLevel.LOW,
                issue=IssueKind.INCONSISTENT_CASING,
                reason=f"{issue.count} values differ only by letter case",
                params={"mode": "lower"},
            )
        )

    if IssueKind.DATE_TEXT in issues:
        issue = issues[IssueKind.DATE_TEXT]
        if (issue.fraction or 0.0) >= DATE_MIN_FRACTION:
            ambiguous = _date_ambiguity(series)
            reason = f"{issue.count} values are dates stored as text"
            if ambiguous:
                reason += f"; day-first assumed for {ambiguous} ambiguous values"
            params: dict[str, Any] = {"day_first": True}
            if _uses_compact_dates(series):
                params["allow_compact"] = True
                reason += "; YYYYMMDD values included"
            actions.append(
                _action(
                    ActionKind.PARSE_DATE,
                    column=column.name,
                    risk=RiskLevel.MEDIUM,
                    issue=IssueKind.DATE_TEXT,
                    reason=reason,
                    params=params,
                )
            )
        else:
            note = f"column '{column.name}' has too few parseable dates to convert safely"
            if note not in notes:
                notes.append(note)
    elif IssueKind.NUMERIC_TEXT in issues:
        actions.extend(_numeric_actions(column, series, issues[IssueKind.NUMERIC_TEXT], notes))

    if IssueKind.CONSTANT_COLUMN in issues:
        actions.append(
            _action(
                ActionKind.DROP_COLUMN,
                column=column.name,
                risk=RiskLevel.MEDIUM,
                issue=IssueKind.CONSTANT_COLUMN,
                reason="column holds a single repeated value",
            )
        )

    for kind, text in (
        (IssueKind.PII_EMAIL, "email addresses"),
        (IssueKind.PII_PHONE, "phone numbers"),
    ):
        if kind in issues:
            note = f"column '{column.name}' contains {text}; mask them before any model call"
            if note not in notes:
                notes.append(note)

    if IssueKind.NULLS in issues and IssueKind.EMPTY_STRINGS not in issues:
        note = f"column '{column.name}' has missing values; imputation needs a human decision"
        if note not in notes:
            notes.append(note)

    return actions


def plan_cleaning(profile: TableProfile, frame: pl.DataFrame) -> CleaningPlan:
    """Build a deterministic plan for ``frame`` from its ``profile``."""

    notes: list[str] = []
    actions: list[CleaningAction] = []
    seen_columns: set[str] = set()

    for column in profile.columns:
        if column.name not in frame.columns or column.name in seen_columns:
            continue
        seen_columns.add(column.name)
        actions.extend(_column_actions(column, frame[column.name], notes))

    if profile.duplicate_rows:
        actions.append(
            _action(
                ActionKind.DEDUPLICATE_ROWS,
                column=None,
                risk=RiskLevel.HIGH,
                issue=IssueKind.DUPLICATE_ROWS,
                reason=f"{profile.duplicate_rows} exact duplicate rows",
                params={"subset": None},
            )
        )

    return CleaningPlan(table=profile.table, actions=actions, notes=notes)


__all__ = ["plan_cleaning"]
