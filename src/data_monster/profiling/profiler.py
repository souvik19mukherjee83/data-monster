from __future__ import annotations

import re
import time
from collections import Counter, defaultdict

import polars as pl

from data_monster.connectors.base import SourceAdapter
from data_monster.core.parsing import COMPACT_DATE, DATE_LIKE, parse_date, parse_decimal
from data_monster.profiling.models import (
    ColumnProfile,
    DataIssue,
    IssueKind,
    Severity,
    TableProfile,
)

#: Placeholder spellings that usually mean "missing".
SENTINEL_VALUES = frozenset(
    {"", "n/a", "na", "null", "none", "nil", "nan", "unknown", "?", "#n/a", "-", "--"}
)

EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
# Phone numbers, not any digit-heavy text: dates such as 2026-02-30 or 20260511
# also match a naive pattern, so the digit count is checked separately.
PHONE_PATTERN = re.compile(r"^\+?\(?\d[\d\s().-]{6,}$")
PHONE_MIN_DIGITS = 9
PHONE_MAX_DIGITS = 15

TOP_VALUES = 5
NULL_WARNING = 0.05
NULL_ERROR = 0.50
SENTINEL_EVIDENCE = 5
CASE_DISTINCT_LIMIT = 30
CASE_VALUE_LIMIT = 40
CASE_EMAIL_LIMIT = 80
DATE_TEXT_THRESHOLD = 0.80
#: Characters allowed in a value before it is considered as a possible number.
#: Letters are excluded so identifiers such as ``C003`` never look numeric.
NUMERIC_LIKE = re.compile(r"^[\s$€£¥()+\-.,\d]+$")


def profile_frame(frame: pl.DataFrame, table: str) -> TableProfile:
    """Profile an in-memory frame and return a table-level report."""
    started = time.perf_counter()
    row_count = frame.height
    duplicate_rows = 0
    if row_count:
        duplicate_rows = row_count - frame.unique().height

    columns = [_profile_column(frame[name]) for name in frame.columns]
    issues: list[DataIssue] = [issue for column in columns for issue in column.issues]

    if duplicate_rows:
        fraction = duplicate_rows / row_count
        issues.insert(
            0,
            DataIssue(
                kind=IssueKind.DUPLICATE_ROWS,
                severity=_severity(fraction, warning=0.01, error=0.10),
                message=f"{duplicate_rows} duplicate rows ({fraction:.1%} of the sample)",
                count=duplicate_rows,
                fraction=round(fraction, 4),
            ),
        )

    return TableProfile(
        table=table,
        row_count=row_count,
        column_count=frame.width,
        duplicate_rows=duplicate_rows,
        columns=columns,
        issues=issues,
        elapsed_ms=round((time.perf_counter() - started) * 1000, 1),
    )


def profile_adapter(adapter: SourceAdapter, table: str, limit: int = 5000) -> TableProfile:
    """Sample a table through an adapter and profile the sample."""
    return profile_frame(adapter.sample(table, limit=limit), table)


def _profile_column(series: pl.Series) -> ColumnProfile:
    row_count = series.len()
    null_count = int(series.null_count())
    non_null = series.drop_nulls()
    distinct_count = int(non_null.n_unique())

    minimum: str | None = None
    maximum: str | None = None
    mean: float | None = None
    if non_null.len() and (series.dtype.is_numeric() or series.dtype.is_temporal()):
        minimum = str(non_null.min())
        maximum = str(non_null.max())
    if non_null.len() and series.dtype.is_numeric():
        raw_mean = non_null.mean()
        mean = float(raw_mean) if raw_mean is not None else None

    top_values: list[tuple[str, int]] = []
    if non_null.len() and distinct_count <= max(TOP_VALUES * 20, 100):
        counts = non_null.value_counts(sort=True).head(TOP_VALUES)
        top_values = [(str(row[0]), int(row[1])) for row in counts.rows()]

    return ColumnProfile(
        name=series.name,
        dtype=str(series.dtype),
        null_count=null_count,
        null_fraction=round(null_count / row_count, 4) if row_count else 0.0,
        distinct_count=distinct_count,
        minimum=minimum,
        maximum=maximum,
        mean=mean,
        top_values=top_values,
        issues=_column_issues(series, row_count, distinct_count),
    )


def _column_issues(series: pl.Series, row_count: int, distinct_count: int) -> list[DataIssue]:
    issues: list[DataIssue] = []
    name = series.name
    if row_count == 0:
        return issues

    null_fraction = series.null_count() / row_count
    if null_fraction >= NULL_WARNING:
        issues.append(
            DataIssue(
                kind=IssueKind.NULLS,
                severity=_severity(null_fraction, warning=NULL_WARNING, error=NULL_ERROR),
                message=f"{series.null_count()} of {row_count} values are null",
                column=name,
                count=int(series.null_count()),
                fraction=round(null_fraction, 4),
            )
        )

    if series.dtype == pl.Utf8:
        issues.extend(_string_issues(series, row_count))

    if 0 < distinct_count == 1 and row_count > 1 and series.null_count() < row_count:
        issues.append(
            DataIssue(
                kind=IssueKind.CONSTANT_COLUMN,
                severity=Severity.WARNING,
                message="column holds a single repeated value; it may be a placeholder",
                column=name,
                count=row_count,
                fraction=1.0,
            )
        )
    return issues


def _string_issues(series: pl.Series, row_count: int) -> list[DataIssue]:
    issues: list[DataIssue] = []
    name = series.name
    text = series.drop_nulls()
    if text.len() == 0:
        return issues

    stripped = text.str.strip_chars()
    empty_mask = stripped == ""
    empty = int(empty_mask.sum() or 0)
    padded_mask = text != stripped
    padded = int(padded_mask.sum() or 0)
    lowered = stripped.str.to_lowercase()
    sentinel_mask = lowered.is_in(sorted(SENTINEL_VALUES)) & ~empty_mask
    sentinel = int(sentinel_mask.sum() or 0)

    if empty:
        fraction = empty / row_count
        issues.append(
            DataIssue(
                kind=IssueKind.EMPTY_STRINGS,
                severity=_severity(fraction, warning=0.05, error=0.30),
                message=f"{empty} values are empty strings rather than nulls",
                column=name,
                count=empty,
                fraction=round(fraction, 4),
            )
        )

    if padded:
        fraction = padded / row_count
        examples = [repr(value) for value in text.filter(padded_mask).head(3).to_list()]
        issues.append(
            DataIssue(
                kind=IssueKind.WHITESPACE,
                severity=_severity(fraction, warning=0.10, error=0.40),
                message=f"{padded} values carry leading or trailing whitespace",
                column=name,
                count=padded,
                fraction=round(fraction, 4),
                evidence=examples,
            )
        )

    if sentinel:
        fraction = sentinel / row_count
        present = lowered.filter(sentinel_mask).unique().sort()
        issues.append(
            DataIssue(
                kind=IssueKind.SENTINEL_VALUES,
                severity=_severity(fraction, warning=0.01, error=0.20),
                message=f"{sentinel} values use placeholder spellings instead of null",
                column=name,
                count=sentinel,
                fraction=round(fraction, 4),
                evidence=present.head(SENTINEL_EVIDENCE).to_list(),
            )
        )

    cases = _case_issue(stripped, row_count)
    if cases is not None:
        issues.append(cases)

    dates = _date_issue(text, row_count)
    if dates is not None:
        issues.append(dates)

    emails = int(stripped.str.contains(EMAIL_PATTERN.pattern).sum() or 0)
    phone_values = {value for value in stripped.to_list() if _looks_like_phone(value)}
    phones = len(phone_values)

    if dates is None:
        numeric, numeric_examples = _numeric_count(stripped, phone_values)
        if numeric:
            fraction = numeric / row_count
            issues.append(
                DataIssue(
                    kind=IssueKind.NUMERIC_TEXT,
                    severity=_severity(fraction, warning=0.50, error=0.95),
                    message=f"{numeric} values are numbers stored as text",
                    column=name,
                    count=numeric,
                    fraction=round(fraction, 4),
                    evidence=numeric_examples,
                )
            )

    if emails:
        fraction = emails / row_count
        issues.append(
            DataIssue(
                kind=IssueKind.PII_EMAIL,
                severity=Severity.WARNING,
                message=f"{emails} email addresses found; mask before sending to a model",
                column=name,
                count=emails,
                fraction=round(fraction, 4),
            )
        )

    if phones:
        fraction = phones / row_count
        issues.append(
            DataIssue(
                kind=IssueKind.PII_PHONE,
                severity=Severity.WARNING,
                message=f"{phones} phone-like values found; mask before sending to a model",
                column=name,
                count=phones,
                fraction=round(fraction, 4),
            )
        )

    return issues


def _looks_like_phone(value: str) -> bool:
    stripped = value.strip()
    if not PHONE_PATTERN.match(stripped):
        return False
    digits = sum(character.isdigit() for character in stripped)
    return PHONE_MIN_DIGITS <= digits <= PHONE_MAX_DIGITS


def _numeric_count(text: pl.Series, excluded: set[str]) -> tuple[int, list[str]]:
    count = 0
    examples: list[str] = []
    for value in text.to_list():
        candidate = value.strip()
        if not candidate or candidate.casefold() in SENTINEL_VALUES or candidate in excluded:
            continue
        if DATE_LIKE.match(candidate) or not NUMERIC_LIKE.match(candidate):
            continue
        if parse_decimal(candidate) is None:
            continue
        count += 1
        if len(examples) < SENTINEL_EVIDENCE:
            examples.append(candidate)
    return count, examples


def _case_issue(stripped: pl.Series, row_count: int) -> DataIssue | None:
    values = [value for value in stripped.to_list() if value]
    if not values:
        return None
    distinct = len(set(values))
    if distinct < 2 or distinct > CASE_DISTINCT_LIMIT:
        return None
    if any(any(character.isspace() for character in value) for value in values):
        return None
    if any(
        len(value) > (CASE_EMAIL_LIMIT if "@" in value else CASE_VALUE_LIMIT) for value in values
    ):
        return None

    groups: dict[str, Counter[str]] = defaultdict(Counter)
    for value in values:
        groups[value.casefold()][value] += 1

    changing = sum(sum(counter.values()) - max(counter.values()) for counter in groups.values())
    if not changing:
        return None
    fraction = changing / row_count
    variants = sorted({value for counter in groups.values() for value in counter})
    return DataIssue(
        kind=IssueKind.INCONSISTENT_CASING,
        severity=_severity(fraction, warning=0.10, error=0.50),
        message=f"{changing} values differ only by letter case ({len(variants)} spellings)",
        column=stripped.name,
        count=changing,
        fraction=round(fraction, 4),
        evidence=variants[:SENTINEL_EVIDENCE],
    )


def _scan_dates(values: list[str], *, allow_compact: bool) -> tuple[int, int, list[str]]:
    parsed = 0
    ambiguous = 0
    examples: list[str] = []
    for value in values:
        result = parse_date(value, allow_compact=allow_compact)
        if result.value is None:
            continue
        parsed += 1
        ambiguous += int(result.ambiguous)
        if len(examples) < SENTINEL_EVIDENCE:
            examples.append(value)
    return parsed, ambiguous, examples


def _date_issue(text: pl.Series, row_count: int) -> DataIssue | None:
    values = [value.strip() for value in text.to_list() if value and value.strip()]
    explicit = [value for value in values if DATE_LIKE.match(value)]
    if not explicit:
        return None

    compact = [value for value in values if COMPACT_DATE.fullmatch(value)]
    parsed, ambiguous, examples = _scan_dates(explicit, allow_compact=False)
    threshold = max(3, int(text.len() * DATE_TEXT_THRESHOLD))

    # Only treat YYYYMMDD as a date when the same column already holds
    # unambiguous dates; otherwise it is far more likely to be an id.
    if parsed < threshold and compact:
        parsed, ambiguous, examples = _scan_dates(explicit + compact, allow_compact=True)

    if parsed < threshold:
        return None
    fraction = parsed / row_count
    detail = f" ({ambiguous} ambiguous)" if ambiguous else ""
    return DataIssue(
        kind=IssueKind.DATE_TEXT,
        severity=Severity.WARNING,
        message=f"{parsed} values are dates stored as text{detail}",
        column=text.name,
        count=parsed,
        fraction=round(fraction, 4),
        evidence=examples,
    )


def _severity(fraction: float, *, warning: float, error: float) -> Severity:
    if fraction >= error:
        return Severity.ERROR
    if fraction >= warning:
        return Severity.WARNING
    return Severity.INFO


__all__ = ["profile_adapter", "profile_frame"]
