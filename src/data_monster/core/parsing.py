"""Deterministic text parsing used by profiling and cleaning.

Both stages must agree on what counts as a number or a date, so the rules live
in one place. Nothing here guesses silently: ambiguous input is reported.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime

#: Formats tried in order. ISO-like formats come first because they are
#: unambiguous; day-first before month-first only matters for ambiguity checks.
DATE_FORMATS: tuple[str, ...] = (
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%d/%m/%Y",
    "%m/%d/%Y",
    "%d-%m-%Y",
    "%m-%d-%Y",
    "%d/%m/%Y %H:%M:%S",
    "%d/%m/%Y %H:%M",
    "%m/%d/%Y %H:%M:%S",
    "%m/%d/%Y %H:%M",
    "%B %d, %Y",
    "%b %d, %Y",
    "%d %B %Y",
    "%d %b %Y",
)
DAY_FIRST_FORMATS = frozenset(
    {
        "%d/%m/%Y",
        "%d-%m-%Y",
        "%d/%m/%Y %H:%M:%S",
        "%d/%m/%Y %H:%M",
        "%d %B %Y",
        "%d %b %Y",
    }
)
MONTH_FIRST_FORMATS = frozenset(
    {
        "%m/%d/%Y",
        "%m-%d-%Y",
        "%m/%d/%Y %H:%M:%S",
        "%m/%d/%Y %H:%M",
        "%B %d, %Y",
        "%b %d, %Y",
    }
)
NUMERIC_FORMATS = frozenset(
    {"%Y-%m-%d", "%Y/%m/%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"}
)

#: Text that plausibly holds a date, optionally with a time. Bare ``YYYYMMDD``
#: is excluded on purpose: it is far more often a numeric id than a date.
DATE_LIKE = re.compile(
    r"^((\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}[-/]\d{1,2}[-/]\d{4})"
    r"(?:[ T]\d{1,2}:\d{2}(?::\d{2})?)?"
    r"|[A-Za-z]{3,9}\.? \d{1,2},? \d{4}|\d{1,2} [A-Za-z]{3,9}\.? \d{4})"
)

_STRIP_WHITESPACE = re.compile(r"\s+")
_NOT_NUMERIC = re.compile(r"[^\d.,()+\-]")
_SIMPLE_NUMBER = re.compile(r"[+-]?\d+(\.\d+)?[eE][+-]?\d+")
_THOUSANDS_DOT = re.compile(r"[+-]?\d{1,3}(\.\d{3})+")
COMPACT_DATE = re.compile(r"^\d{8}$")


@dataclass(frozen=True)
class ParsedDate:
    """Result of parsing one value, including whether the reading was ambiguous."""

    value: date | datetime | None
    ambiguous: bool = False
    format: str | None = None


def normalize_space(text: str) -> str:
    """Collapse every run of whitespace to one space and strip the ends."""

    return _STRIP_WHITESPACE.sub(" ", text).strip()


def parse_date(
    raw: str | None, *, day_first: bool | None = None, allow_compact: bool = False
) -> ParsedDate:
    """Parse a date, reporting ambiguity instead of guessing.

    ``05/03/2024`` is both 5 March and 3 May. When both readings are valid and
    ``day_first`` is not set, the value is returned with ``ambiguous=True`` so
    the cleaning planner can require human approval. ``allow_compact`` enables
    ``YYYYMMDD``; it is off by default because that shape is often an id.
    """

    if raw is None:
        return ParsedDate(None)
    text = normalize_space(raw)
    if not text:
        return ParsedDate(None)

    formats = (*DATE_FORMATS, "%Y%m%d") if allow_compact else DATE_FORMATS
    matches: list[tuple[str, date | datetime]] = []
    for fmt in formats:
        try:
            parsed = datetime.strptime(text, fmt)
        except ValueError:
            continue
        matches.append((fmt, parsed if "%H" in fmt else parsed.date()))
    if not matches:
        return ParsedDate(None)

    if day_first is not None:
        preferred = DAY_FIRST_FORMATS if day_first else MONTH_FIRST_FORMATS
        for fmt, value in matches:
            if fmt in preferred or fmt in NUMERIC_FORMATS:
                return ParsedDate(value, ambiguous=False, format=fmt)
        return ParsedDate(matches[0][1], ambiguous=False, format=matches[0][0])

    day_first_match = next(((f, v) for f, v in matches if f in DAY_FIRST_FORMATS), None)
    month_first_match = next(((f, v) for f, v in matches if f in MONTH_FIRST_FORMATS), None)
    if day_first_match and month_first_match and day_first_match[1] != month_first_match[1]:
        return ParsedDate(day_first_match[1], ambiguous=True, format=day_first_match[0])

    fmt, value = matches[0]
    return ParsedDate(value, ambiguous=False, format=fmt)


def parse_decimal(raw: str | None, *, decimal_hint: str = ".") -> float | None:
    """Parse a number written for humans: currency signs, thousands marks, ()

    Rules:

    - when both ``.`` and ``,`` appear, the right-most one is the decimal mark;
    - a single separator is treated as the decimal mark unless it is repeated in
      groups of three, which is the thousands convention;
    - parentheses mean a negative value;
    - anything else that is not a number returns ``None`` (never zero).
    """

    if raw is None:
        return None
    text = raw.strip()
    if not text:
        return None

    if _SIMPLE_NUMBER.fullmatch(text):
        return float(text)

    if re.search(r"[A-Za-z]", text):
        # Allow a three-letter currency code, but not identifiers such as C003.
        text = re.sub(r"^[A-Za-z]{3}\s+|\s+[A-Za-z]{3}$", "", text)
        if re.search(r"[A-Za-z]", text):
            return None

    negative = text.startswith("(") and text.endswith(")")
    text = _NOT_NUMERIC.sub("", text).replace("(", "").replace(")", "")
    if text in {"", "-", "+", ".", ","}:
        return None

    if "," in text and "." in text:
        if text.rfind(",") > text.rfind("."):
            text = text.replace(".", "").replace(",", ".")
        else:
            text = text.replace(",", "")
    elif "," in text:
        if decimal_hint == ",":
            text = text.replace(".", "").replace(",", ".")
        elif re.fullmatch(r"[+-]?\d{1,3}(,\d{3})+", text):
            text = text.replace(",", "")
        elif text.count(",") == 1:
            text = text.replace(",", ".")
        else:
            return None
    elif text.count(".") > 1:
        if _THOUSANDS_DOT.fullmatch(text):
            text = text.replace(".", "")
        else:
            return None

    try:
        value = float(text)
    except ValueError:
        return None
    return -abs(value) if negative else value


def detect_decimal_separator(values: Iterable[str]) -> tuple[str, bool]:
    """Infer the decimal mark for a column.

    Returns the preferred separator and whether the column is ambiguous. A
    column whose separator usage is mostly consistent is safe to cast; one with
    real disagreement is not, and the planner asks a human.
    """

    dot_votes = comma_votes = 0
    for raw in values:
        text = raw.strip()
        if not text:
            continue
        if "," in text and "." in text:
            if text.rfind(",") > text.rfind("."):
                comma_votes += 1
            else:
                dot_votes += 1
            continue
        if "," in text:
            if not re.fullmatch(r"[+-]?\d{1,3}(,\d{3})+", text):
                comma_votes += 1
        elif "." in text and text.count(".") == 1:
            tail = text.rsplit(".", 1)[1]
            if len(tail) == 2:
                dot_votes += 1

    total = dot_votes + comma_votes
    if total == 0:
        return ".", False
    if comma_votes > dot_votes:
        preferred = ","
        minority = dot_votes
    else:
        preferred = "."
        minority = comma_votes
    return preferred, total >= 4 and minority / total >= 0.2


__all__ = [
    "DATE_FORMATS",
    "DATE_LIKE",
    "ParsedDate",
    "detect_decimal_separator",
    "normalize_space",
    "parse_date",
    "parse_decimal",
]
