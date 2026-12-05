"""Deterministic cleaning actions and plan execution.

Every function here is pure with respect to the input frame: it returns a new
frame. Nothing is written to a source. Counts and before/after samples are
returned so the ledger and the review UI can show exactly what changed.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import date, datetime, time

import polars as pl

from data_monster.cleaning.models import (
    ActionKind,
    ActionOutcome,
    CleaningAction,
    CleaningPlan,
    OutcomeStatus,
)
from data_monster.core.parsing import (
    DATE_FORMATS,
    detect_decimal_separator,
    normalize_space,
    parse_date,
    parse_decimal,
)

SAMPLE_LIMIT = 3
NULL_DISPLAY = "<null>"
EMPTY_DISPLAY = "<empty>"


@dataclass
class CleaningResult:
    """The transformed frame plus one outcome per planned action."""

    frame: pl.DataFrame
    outcomes: list[ActionOutcome] = field(default_factory=list)

    @property
    def applied_ids(self) -> list[str]:
        return [item.action_id for item in self.outcomes if item.status is OutcomeStatus.APPLIED]

    @property
    def awaiting_approval(self) -> list[str]:
        return [
            item.action_id
            for item in self.outcomes
            if item.status is OutcomeStatus.AWAITING_APPROVAL
        ]

    @property
    def failed(self) -> list[ActionOutcome]:
        return [item for item in self.outcomes if item.status is OutcomeStatus.FAILED]


@dataclass
class ColumnChange:
    series: pl.Series
    values_changed: int
    failed_values: int = 0
    sample: list[tuple[str, str]] = field(default_factory=list)


def _display(value: object) -> str:
    if value is None:
        return NULL_DISPLAY
    if value == "":
        return EMPTY_DISPLAY
    return str(value)


def _changed_pairs(
    before: pl.Series, after: pl.Series, limit: int = SAMPLE_LIMIT
) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    for old, new in zip(before.to_list(), after.to_list(), strict=True):
        if old == new:
            continue
        pairs.append((_display(old), _display(new)))
        if len(pairs) >= limit:
            break
    return pairs


def _count_changed(before: pl.Series, after: pl.Series) -> int:
    return sum(1 for old, new in zip(before.to_list(), after.to_list(), strict=True) if old != new)


def _require_string(series: pl.Series) -> None:
    if series.dtype != pl.Utf8:
        raise ValueError(f"column {series.name!r} is {series.dtype}, expected text")


def trim_whitespace(series: pl.Series) -> ColumnChange:
    """Strip the ends and collapse internal runs of whitespace."""

    _require_string(series)
    cleaned = series.str.replace_all(r"\s+", " ").str.strip_chars()
    return ColumnChange(
        series=cleaned,
        values_changed=_count_changed(series, cleaned),
        sample=_changed_pairs(series, cleaned),
    )


def empty_to_null(series: pl.Series) -> ColumnChange:
    """Turn whitespace-only strings into real nulls."""

    _require_string(series)
    mask = (series.str.strip_chars() == "").fill_null(False)
    cleaned = (
        series.to_frame()
        .select(pl.when(mask).then(None).otherwise(pl.col(series.name)).alias(series.name))
        .to_series()
    )
    changed = int(mask.sum() or 0)
    return ColumnChange(
        series=cleaned,
        values_changed=changed,
        sample=_changed_pairs(series, cleaned),
    )


def sentinel_to_null(series: pl.Series, tokens: Collection[str]) -> ColumnChange:
    """Turn placeholder spellings such as ``N/A`` into nulls."""

    _require_string(series)
    lowered = set(token.casefold() for token in tokens)
    mask = series.str.strip_chars().str.to_lowercase().is_in(sorted(lowered)).fill_null(False)
    cleaned = (
        series.to_frame()
        .select(pl.when(mask).then(None).otherwise(pl.col(series.name)).alias(series.name))
        .to_series()
    )
    return ColumnChange(
        series=cleaned,
        values_changed=int(mask.sum() or 0),
        sample=_changed_pairs(series, cleaned),
    )


def normalize_case(series: pl.Series, mode: str) -> ColumnChange:
    """Lower-case, upper-case, or title-case a categorical column."""

    _require_string(series)
    if mode == "lower":
        cleaned = series.str.to_lowercase()
    elif mode == "upper":
        cleaned = series.str.to_uppercase()
    elif mode == "title":
        cleaned = series.str.to_titlecase()
    else:
        raise ValueError(f"unknown case mode {mode!r}")
    return ColumnChange(
        series=cleaned,
        values_changed=_count_changed(series, cleaned),
        sample=_changed_pairs(series, cleaned),
    )


def strip_currency(series: pl.Series) -> ColumnChange:
    """Remove currency signs and separators, leaving a parseable number."""

    _require_string(series)
    cleaned = series.str.replace_all(r"[^\d.,()+\-]", "")
    return ColumnChange(
        series=cleaned,
        values_changed=_count_changed(series, cleaned),
        sample=_changed_pairs(series, cleaned),
    )


def cast_numeric(series: pl.Series, decimal_separator: str | None = None) -> ColumnChange:
    """Parse human-formatted numbers into ``Float64``.

    Values that cannot be parsed become null and are counted as failures; the
    action never substitutes zero.
    """

    _require_string(series)
    values = [value for value in series.to_list() if value is not None and value.strip()]
    hint = decimal_separator or detect_decimal_separator(values)[0]
    parsed: list[float | None] = [parse_decimal(value, decimal_hint=hint) for value in series]
    cleaned = pl.Series(series.name, parsed, dtype=pl.Float64)
    failed = sum(
        1
        for value, result in zip(series.to_list(), parsed, strict=True)
        if value is not None and value.strip() and result is None
    )
    return ColumnChange(
        series=cleaned,
        values_changed=int(cleaned.is_not_null().sum() or 0),
        failed_values=failed,
        sample=_changed_pairs(series, cleaned),
    )


def parse_date_column(
    series: pl.Series,
    formats: Collection[str] | None = None,
    day_first: bool | None = None,
    allow_compact: bool = False,
) -> ColumnChange:
    """Parse text dates into ``Date`` or ``Datetime``, keeping time when present."""

    _require_string(series)
    allowed = set(DATE_FORMATS)
    if allow_compact:
        allowed.add("%Y%m%d")
    if formats is not None:
        allowed = {normalize_space(fmt) for fmt in formats}
        for fmt in allowed:
            if fmt not in DATE_FORMATS and not (allow_compact and fmt == "%Y%m%d"):
                raise ValueError(f"unsupported date format {fmt!r}")

    parsed: list[date | datetime | None] = []
    for value in series.to_list():
        result = parse_date(value, day_first=day_first, allow_compact=allow_compact)
        if result.value is None or (result.format is not None and result.format not in allowed):
            parsed.append(None)
        else:
            parsed.append(result.value)

    with_time = any(
        isinstance(value, datetime) and (value.hour or value.minute or value.second)
        for value in parsed
    )
    if with_time:
        parsed = [
            datetime.combine(value, time.min)
            if isinstance(value, date) and not isinstance(value, datetime)
            else value
            for value in parsed
        ]
    dtype = pl.Datetime("us") if with_time else pl.Date
    cleaned = pl.Series(series.name, parsed, dtype=dtype)
    failed = sum(
        1
        for value, result in zip(series.to_list(), parsed, strict=True)
        if value is not None and value.strip() and result is None
    )
    return ColumnChange(
        series=cleaned,
        values_changed=int(cleaned.is_not_null().sum() or 0),
        failed_values=failed,
        sample=_changed_pairs(series, cleaned),
    )


def map_values(
    series: pl.Series, mapping: dict[str, str], case_sensitive: bool = False
) -> ColumnChange:
    """Replace known spellings, for example country or status vocabularies."""

    _require_string(series)
    lookup = {key: value for key, value in mapping.items()}
    if not case_sensitive:
        lookup = {key.casefold(): value for key, value in lookup.items()}

    def convert(value: str | None) -> str | None:
        if value is None:
            return None
        key = normalize_space(value) if case_sensitive else normalize_space(value).casefold()
        return lookup.get(key, value)

    cleaned = pl.Series(series.name, [convert(value) for value in series.to_list()], dtype=pl.Utf8)
    return ColumnChange(
        series=cleaned,
        values_changed=_count_changed(series, cleaned),
        sample=_changed_pairs(series, cleaned),
    )


def _apply_column_action(
    frame: pl.DataFrame, action: CleaningAction
) -> tuple[pl.DataFrame, ActionOutcome]:
    column = action.column
    if column is None:
        raise ValueError(f"action {action.kind} requires a column")
    if column not in frame.columns:
        raise ValueError(f"column {column!r} does not exist")

    series = frame[column]
    params = action.params
    if action.kind is ActionKind.TRIM_WHITESPACE:
        change = trim_whitespace(series)
    elif action.kind is ActionKind.EMPTY_TO_NULL:
        change = empty_to_null(series)
    elif action.kind is ActionKind.SENTINEL_TO_NULL:
        change = sentinel_to_null(series, params.get("tokens", ()))
    elif action.kind is ActionKind.NORMALIZE_CASE:
        change = normalize_case(series, params.get("mode", "lower"))
    elif action.kind is ActionKind.STRIP_CURRENCY:
        change = strip_currency(series)
    elif action.kind is ActionKind.CAST_NUMERIC:
        change = cast_numeric(series, params.get("decimal_separator"))
    elif action.kind is ActionKind.PARSE_DATE:
        change = parse_date_column(
            series,
            formats=params.get("formats"),
            day_first=params.get("day_first"),
            allow_compact=bool(params.get("allow_compact", False)),
        )
    elif action.kind is ActionKind.MAP_VALUES:
        change = map_values(
            series,
            params.get("mapping", {}),
            case_sensitive=bool(params.get("case_sensitive", False)),
        )
    else:
        raise ValueError(f"{action.kind} is not a column action")

    outcome = ActionOutcome(
        action_id=action.id,
        kind=action.kind,
        column=column,
        status=OutcomeStatus.APPLIED,
        values_changed=change.values_changed,
        failed_values=change.failed_values,
        sample=change.sample,
    )
    return frame.with_columns(change.series.alias(column)), outcome


def apply_action(frame: pl.DataFrame, action: CleaningAction) -> tuple[pl.DataFrame, ActionOutcome]:
    """Apply one action, raising on invalid parameters."""

    if action.kind is ActionKind.DEDUPLICATE_ROWS:
        subset = action.params.get("subset")
        if subset is not None:
            missing = [column for column in subset if column not in frame.columns]
            if missing:
                raise ValueError(f"deduplicate subset has unknown columns: {missing}")
        cleaned = frame.unique(subset=subset, keep="first", maintain_order=True)
        return cleaned, ActionOutcome(
            action_id=action.id,
            kind=action.kind,
            status=OutcomeStatus.APPLIED,
            rows_removed=frame.height - cleaned.height,
        )

    if action.kind is ActionKind.DROP_COLUMN:
        if action.column is None or action.column not in frame.columns:
            raise ValueError(f"column {action.column!r} does not exist")
        return frame.drop(action.column), ActionOutcome(
            action_id=action.id,
            kind=action.kind,
            column=action.column,
            status=OutcomeStatus.APPLIED,
            values_changed=frame.height,
        )

    return _apply_column_action(frame, action)


def apply_plan(
    frame: pl.DataFrame,
    plan: CleaningPlan,
    *,
    approved: Collection[str] = (),
) -> CleaningResult:
    """Apply every low-risk action and every approved action, in plan order.

    Actions that require approval and were not approved are reported as
    ``AWAITING_APPROVAL``; they do not block the rest of the plan.
    """

    plan_ids = {action.id for action in plan.actions}
    unknown = set(approved) - plan_ids
    if unknown:
        raise ValueError(f"approved ids not in plan: {sorted(unknown)}")

    result = CleaningResult(frame=frame)
    current = frame
    for action in plan.actions:
        if action.requires_approval and action.id not in approved:
            result.outcomes.append(
                ActionOutcome(
                    action_id=action.id,
                    kind=action.kind,
                    column=action.column,
                    status=OutcomeStatus.AWAITING_APPROVAL,
                )
            )
            continue
        try:
            current, outcome = apply_action(current, action)
        except (ValueError, pl.exceptions.PolarsError) as exc:
            result.outcomes.append(
                ActionOutcome(
                    action_id=action.id,
                    kind=action.kind,
                    column=action.column,
                    status=OutcomeStatus.FAILED,
                    error=str(exc),
                )
            )
            continue
        result.outcomes.append(outcome)

    result.frame = current
    return result


__all__ = [
    "CleaningResult",
    "ColumnChange",
    "apply_action",
    "apply_plan",
    "cast_numeric",
    "empty_to_null",
    "map_values",
    "normalize_case",
    "parse_date_column",
    "sentinel_to_null",
    "strip_currency",
    "trim_whitespace",
]
