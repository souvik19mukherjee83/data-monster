"""Deterministic, evidence-based semantic classification.

The classifier never calls a model. Every decision is a rule over the dtype,
the observed values in a bounded sample, the column name, and the profile.
Each rule appends evidence, so a reviewer can see why a column was typed the
way it was and override it later without guessing.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

import polars as pl

from data_monster.core.parsing import DATE_LIKE, parse_date, parse_decimal
from data_monster.profiling.models import ColumnProfile, TableProfile
from data_monster.profiling.profiler import EMAIL_PATTERN, SENTINEL_VALUES
from data_monster.semantics.models import (
    ColumnSemantics,
    EvidenceSource,
    SemanticType,
    TableSemantics,
    TypeEvidence,
)

URL_PATTERN = re.compile(r"^https?://\S+$")
UUID_PATTERN = re.compile(r"^[0-9a-fA-F]{8}-([0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$")
COUNTRY_PATTERN = re.compile(r"^[A-Z]{2}$")
PHONE_PATTERN = re.compile(r"^\+?\(?\d[\d\s().-]{6,}$")
NUMERIC_LIKE = re.compile(r"^[\s$€£¥()+\-.,\d]+$")
TIME_IN_VALUE = re.compile(r"\d{1,2}:\d{2}")

ID_NAME = re.compile(r"(^|_)(id|uuid|guid|key|code|number|no|ref|reference|sku)$", re.IGNORECASE)
DATE_NAME = re.compile(
    r"(date|day|month|year|time|timestamp|created|updated|signup|ordered|shipped|_at$)",
    re.IGNORECASE,
)
STATUS_NAME = re.compile(
    r"(status|state|stage|flag|category|segment|tier|type|kind|channel|method|result)",
    re.IGNORECASE,
)
NAME_NAME = re.compile(
    r"(^name$|full_?name|first_?name|last_?name|middle_?name|contact_?name|person)",
    re.IGNORECASE,
)
ADDRESS_NAME = re.compile(r"(address|street|city|town|region|province|postal|zip)", re.IGNORECASE)
COUNTRY_NAME = re.compile(r"(country|nation)", re.IGNORECASE)
CURRENCY_CODE_NAME = re.compile(r"(currency|ccy)", re.IGNORECASE)
CURRENCY_NAME = re.compile(
    r"(amount|price|cost|revenue|total|subtotal|value|salary|fee|balance|profit|"
    r"sales|spend|budget|payment|discount|tax)",
    re.IGNORECASE,
)
QUANTITY_NAME = re.compile(
    r"(qty|quantity|count|units|stock|items|orders|visits|clicks|views|number)",
    re.IGNORECASE,
)
PERCENTAGE_NAME = re.compile(r"(pct|percent|percentage|share|margin|ratio)", re.IGNORECASE)

MAX_SCAN = 5_000
SAMPLE_VALUES = 5
SAMPLE_LENGTH = 80
MIN_VALUE_COVERAGE = 0.80


def _values(series: pl.Series) -> list[str]:
    non_null = series.drop_nulls()
    if non_null.len() > MAX_SCAN:
        non_null = non_null.head(MAX_SCAN)
    return [value for value in (str(item).strip() for item in non_null.to_list()) if value]


def _samples(values: Iterable[str]) -> list[str]:
    seen: list[str] = []
    for value in values:
        shortened = value if len(value) <= SAMPLE_LENGTH else value[:SAMPLE_LENGTH] + "…"
        if shortened not in seen:
            seen.append(shortened)
        if len(seen) >= SAMPLE_VALUES:
            break
    return seen


def _coverage(values: list[str], predicate) -> float:
    if not values:
        return 0.0
    return sum(1 for value in values if predicate(value)) / len(values)


def _is_phone(value: str) -> bool:
    if not PHONE_PATTERN.match(value):
        return False
    digits = sum(character.isdigit() for character in value)
    return 9 <= digits <= 15


def _is_number(value: str) -> bool:
    if not value or value.casefold() in SENTINEL_VALUES or DATE_LIKE.match(value):
        return False
    if not NUMERIC_LIKE.match(value):
        return False
    return parse_decimal(value) is not None


def _is_boolean(value: str) -> bool:
    return value.casefold() in {"true", "false", "yes", "no", "y", "n", "t", "f", "1", "0"}


def _is_date(value: str) -> bool:
    return parse_date(value).value is not None


def _numeric_type(name: str) -> tuple[SemanticType, float]:
    if PERCENTAGE_NAME.search(name):
        return SemanticType.PERCENTAGE, 0.85
    if CURRENCY_NAME.search(name):
        return SemanticType.CURRENCY, 0.9
    if ID_NAME.search(name):
        return SemanticType.IDENTIFIER, 0.85
    if QUANTITY_NAME.search(name):
        return SemanticType.QUANTITY, 0.85
    return SemanticType.QUANTITY, 0.6


def _string_type(
    name: str,
    values: list[str],
    profile: ColumnProfile,
    non_null_count: int,
) -> tuple[SemanticType, float, list[TypeEvidence]]:
    evidence: list[TypeEvidence] = []
    email = _coverage(values, lambda value: bool(EMAIL_PATTERN.match(value)))
    phone = _coverage(values, _is_phone)
    url = _coverage(values, lambda value: bool(URL_PATTERN.match(value)))
    boolean = _coverage(values, _is_boolean)
    country = _coverage(values, lambda value: bool(COUNTRY_PATTERN.match(value)))
    date = _coverage(values, _is_date)
    number = _coverage(values, _is_number)
    uuid = _coverage(values, lambda value: bool(UUID_PATTERN.match(value)))

    if email >= MIN_VALUE_COVERAGE:
        evidence.append(
            TypeEvidence(source=EvidenceSource.VALUES, detail="values match email", weight=0.99)
        )
        return SemanticType.EMAIL, 0.99, evidence
    if url >= MIN_VALUE_COVERAGE:
        evidence.append(
            TypeEvidence(source=EvidenceSource.VALUES, detail="values match URL", weight=0.95)
        )
        return SemanticType.URL, 0.95, evidence
    if uuid >= MIN_VALUE_COVERAGE:
        evidence.append(
            TypeEvidence(source=EvidenceSource.VALUES, detail="values are UUIDs", weight=0.95)
        )
        return SemanticType.IDENTIFIER, 0.95, evidence
    if phone >= MIN_VALUE_COVERAGE:
        evidence.append(
            TypeEvidence(source=EvidenceSource.VALUES, detail="values match phone", weight=0.9)
        )
        return SemanticType.PHONE, 0.9, evidence

    if date >= MIN_VALUE_COVERAGE and date > 0:
        timed = any(TIME_IN_VALUE.search(value) for value in values)
        kind = SemanticType.DATETIME if timed else SemanticType.DATE
        evidence.append(
            TypeEvidence(source=EvidenceSource.VALUES, detail="values parse as dates", weight=0.85)
        )
        return kind, 0.85, evidence

    if boolean >= MIN_VALUE_COVERAGE and boolean > 0:
        evidence.append(
            TypeEvidence(
                source=EvidenceSource.VALUES, detail="values are boolean-like", weight=0.85
            )
        )
        return SemanticType.BOOLEAN, 0.85, evidence

    if number >= MIN_VALUE_COVERAGE and number > 0:
        kind, confidence = _numeric_type(name)
        evidence.append(
            TypeEvidence(source=EvidenceSource.VALUES, detail="values are numeric text", weight=0.8)
        )
        evidence.append(
            TypeEvidence(
                source=EvidenceSource.COLUMN_NAME, detail="name suggests magnitude", weight=0.2
            )
        )
        return kind, max(confidence, 0.8), evidence

    if (
        country >= MIN_VALUE_COVERAGE
        and country > 0
        and (COUNTRY_NAME.search(name) or ADDRESS_NAME.search(name))
    ):
        evidence.append(
            TypeEvidence(
                source=EvidenceSource.VALUES, detail="two-letter country codes", weight=0.85
            )
        )
        return SemanticType.COUNTRY_CODE, 0.85, evidence

    if CURRENCY_CODE_NAME.search(name) and 0 < profile.distinct_count <= 20:
        evidence.append(
            TypeEvidence(
                source=EvidenceSource.COLUMN_NAME,
                detail="name suggests a currency code",
                weight=0.75,
            )
        )
        return SemanticType.CURRENCY_CODE, 0.75, evidence

    if COUNTRY_NAME.search(name) and 0 < profile.distinct_count <= 300:
        evidence.append(
            TypeEvidence(
                source=EvidenceSource.COLUMN_NAME,
                detail="name and cardinality suggest a country",
                weight=0.8,
            )
        )
        return SemanticType.COUNTRY_CODE, 0.8, evidence

    if ID_NAME.search(name):
        evidence.append(
            TypeEvidence(
                source=EvidenceSource.COLUMN_NAME, detail="name is identifier-like", weight=0.8
            )
        )
        uniqueness = profile.distinct_count / max(non_null_count, 1)
        evidence.append(
            TypeEvidence(
                source=EvidenceSource.PROFILE,
                detail=(
                    f"{profile.distinct_count} distinct values across {non_null_count} rows "
                    f"({uniqueness:.0%} unique)"
                ),
                weight=0.2,
            )
        )
        return SemanticType.IDENTIFIER, 0.85 if uniqueness >= 0.9 else 0.75, evidence

    if STATUS_NAME.search(name) and 0 < profile.distinct_count <= 30:
        evidence.append(
            TypeEvidence(
                source=EvidenceSource.COLUMN_NAME, detail="name is categorical", weight=0.8
            )
        )
        return SemanticType.STATUS, 0.8, evidence

    if ADDRESS_NAME.search(name):
        evidence.append(
            TypeEvidence(
                source=EvidenceSource.COLUMN_NAME, detail="name suggests geography", weight=0.8
            )
        )
        return (
            SemanticType.COUNTRY_CODE if country >= MIN_VALUE_COVERAGE else SemanticType.ADDRESS,
            0.75,
            evidence,
        )

    if NAME_NAME.search(name):
        evidence.append(
            TypeEvidence(
                source=EvidenceSource.COLUMN_NAME,
                detail="name suggests a person or entity",
                weight=0.8,
            )
        )
        return SemanticType.NAME, 0.8, evidence

    evidence.append(
        TypeEvidence(source=EvidenceSource.VALUES, detail="no specific pattern matched")
    )
    return SemanticType.TEXT, 0.4, evidence


def _classify_column(series: pl.Series, profile: ColumnProfile) -> ColumnSemantics:
    name = series.name
    dtype = series.dtype
    values = _values(series)
    evidence: list[TypeEvidence] = []

    if dtype == pl.Boolean:
        kind, confidence = SemanticType.BOOLEAN, 0.99
        evidence.append(
            TypeEvidence(source=EvidenceSource.DTYPE, detail="boolean dtype", weight=0.99)
        )
    elif dtype == pl.Date:
        kind, confidence = SemanticType.DATE, 0.99
        evidence.append(TypeEvidence(source=EvidenceSource.DTYPE, detail="date dtype", weight=0.99))
    elif dtype.is_temporal():
        kind, confidence = SemanticType.DATETIME, 0.99
        evidence.append(
            TypeEvidence(source=EvidenceSource.DTYPE, detail="datetime dtype", weight=0.99)
        )
    elif dtype.is_numeric():
        kind, confidence = _numeric_type(name)
        evidence.append(
            TypeEvidence(source=EvidenceSource.DTYPE, detail="numeric dtype", weight=0.8)
        )
        evidence.append(
            TypeEvidence(
                source=EvidenceSource.COLUMN_NAME, detail="name suggests magnitude", weight=0.2
            )
        )
    else:
        kind, confidence, evidence = _string_type(
            name, values, profile, int(series.drop_nulls().len())
        )

    if kind is SemanticType.UNKNOWN:
        confidence = 0.0

    is_pii = kind in {
        SemanticType.EMAIL,
        SemanticType.PHONE,
        SemanticType.NAME,
        SemanticType.ADDRESS,
    }
    is_metric = kind in {SemanticType.CURRENCY, SemanticType.QUANTITY, SemanticType.PERCENTAGE}
    is_time = kind in {SemanticType.DATE, SemanticType.DATETIME}
    is_dimension = kind in {
        SemanticType.STATUS,
        SemanticType.COUNTRY_CODE,
        SemanticType.CURRENCY_CODE,
        SemanticType.BOOLEAN,
        SemanticType.DATE,
        SemanticType.DATETIME,
        SemanticType.TEXT,
        SemanticType.NAME,
        SemanticType.ADDRESS,
    }

    return ColumnSemantics(
        name=name,
        dtype=str(dtype),
        semantic_type=kind,
        confidence=round(confidence, 2),
        null_fraction=profile.null_fraction,
        distinct_count=profile.distinct_count,
        samples=_samples(values),
        evidence=evidence,
        is_pii=is_pii,
        is_metric=is_metric,
        is_dimension=is_dimension,
        is_time=is_time,
    )


def _primary_key(columns: list[ColumnSemantics], row_count: int) -> str | None:
    candidates = [
        column
        for column in columns
        if column.semantic_type is SemanticType.IDENTIFIER
        and column.null_fraction == 0
        and row_count > 0
        and column.distinct_count == row_count
    ]
    if not candidates:
        return None

    def rank(column: ColumnSemantics) -> tuple[int, str]:
        lowered = column.name.casefold()
        if lowered == "id":
            return (0, lowered)
        if lowered.endswith("_id"):
            return (1, lowered)
        return (2, lowered)

    return min(candidates, key=rank).name


def classify_table(
    frame: pl.DataFrame,
    profile: TableProfile,
    *,
    source_id: str,
    snapshot_key: str,
) -> TableSemantics:
    """Classify every column and name a likely primary key.

    The profile and frame must describe the same rows. ``snapshot_key`` records
    the exact curated bytes this interpretation applies to.
    """

    by_name = {column.name: column for column in profile.columns}
    columns = [
        _classify_column(frame[name], by_name[name]) for name in frame.columns if name in by_name
    ]

    notes: list[str] = []
    low_confidence = [column.name for column in columns if column.confidence < 0.6]
    if low_confidence:
        notes.append("low-confidence columns need review: " + ", ".join(sorted(low_confidence)))
    pii = [column.name for column in columns if column.is_pii]
    if pii:
        notes.append("PII columns must be masked before any model call: " + ", ".join(pii))

    primary_key = _primary_key(columns, profile.row_count)
    if primary_key is None:
        notes.append("no primary key candidate found; check identifier uniqueness")

    return TableSemantics(
        source_id=source_id,
        table=profile.table,
        snapshot_key=snapshot_key,
        row_count=profile.row_count,
        columns=columns,
        primary_key=primary_key,
        notes=notes,
    )


__all__ = ["classify_table"]
