"""File adapter for CSV, Parquet, and Excel workbooks.

Files are treated as immutable inputs. Excel workbooks are the messiest case:
they routinely contain title rows, blank separator rows, and headers that are
not on row one. The adapter therefore inspects the raw grid and reports what it
found instead of trusting the first row.
"""

from __future__ import annotations

import re
from pathlib import Path

import polars as pl

from data_monster.connectors.base import AdapterError, SourceAdapter, UnsupportedSourceError
from data_monster.connectors.models import (
    Capabilities,
    ColumnInfo,
    ObjectKind,
    ProbeResult,
    SourceKind,
    TableInfo,
)
from data_monster.connectors.patterns import NUMERIC_TEXT, WATERMARK_NAME

_EXCEL_SUFFIXES = {".xlsx", ".xlsm", ".xlsb"}
_TABLE_NAME_CLEANUP = re.compile(r"[^0-9A-Za-z_]+")

#: How many leading rows to inspect when looking for a header row.
HEADER_SCAN_ROWS = 15


def table_name_from_path(path: Path) -> str:
    """Derive a stable, identifier-safe table name from a file name."""
    stem = _TABLE_NAME_CLEANUP.sub("_", path.stem).strip("_")
    return stem.lower() or "data"


def sanitize_headers(values: list[str], width: int) -> list[str]:
    """Turn raw header cells into unique, non-empty column names."""
    names: list[str] = []
    seen: dict[str, int] = {}
    for index in range(width):
        raw = values[index] if index < len(values) else ""
        name = " ".join(str(raw).split())
        if not name:
            name = f"column_{index + 1}"
        count = seen.get(name, 0) + 1
        seen[name] = count
        names.append(name if count == 1 else f"{name}_{count}")
    return names


def detect_header_row(frame: pl.DataFrame, scan_rows: int = HEADER_SCAN_ROWS) -> int | None:
    """Return the index of the most likely header row, or ``None``.

    A header row is filled, unique, and made only of text. Title rows fail the
    fill test because merged cells leave the rest of the row empty; data rows
    fail the text test as soon as they contain a number.
    """
    if frame.height == 0 or frame.width == 0:
        return None
    window = frame.head(scan_rows).select(pl.all().cast(pl.Utf8, strict=False))
    for index, values in enumerate(window.rows()):
        cells = ["" if value is None else str(value).strip() for value in values]
        filled = [cell for cell in cells if cell]
        if len(filled) / len(cells) < 0.8:
            continue
        if len(set(filled)) / len(filled) < 0.9:
            continue
        if any(NUMERIC_TEXT.match(cell) for cell in filled):
            continue
        return index
    return None


class FileAdapter(SourceAdapter):
    """Read-only adapter over one CSV, Parquet, or Excel file."""

    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)
        if not self._path.exists():
            raise AdapterError(f"file not found: {self._path}")
        self.kind = _kind_from_suffix(self._path)
        self._frames: dict[str, pl.DataFrame] = {}
        self._sheet_names: list[str] | None = None

    # ------------------------------------------------------------------ probe

    def probe(self) -> ProbeResult:
        capabilities = Capabilities(
            query_pushdown=False,
            row_counts=True,
            exact_row_count=True,
            comments=False,
            cdc=False,
            sampling=True,
        )
        watermarks: list[str] = []
        notes = ["file source: changes are detected by hashing a fresh snapshot"]
        for table in self.list_tables():
            for column in table.columns:
                if WATERMARK_NAME.search(column.name):
                    watermarks.append(f"{table.name}.{column.name}")
        if watermarks:
            capabilities.watermark_columns = watermarks
        else:
            notes.append("no timestamp-like watermark columns found")
        capabilities.notes.extend(notes)
        return ProbeResult(
            source_kind=self.kind,
            identity=str(self._path.resolve()),
            server_version=None,
            capabilities=capabilities,
            latency_ms=0.0,
            warnings=[],
        )

    # -------------------------------------------------------------- discovery

    def list_tables(self) -> list[TableInfo]:
        tables: list[TableInfo] = []
        for name in self._table_names():
            frame = self._frame(name)
            kind = ObjectKind.SHEET if self.kind is SourceKind.EXCEL else ObjectKind.FILE
            tables.append(
                TableInfo(
                    name=name,
                    kind=kind,
                    columns=[
                        ColumnInfo(
                            name=column,
                            native_type=str(dtype),
                            ordinal=ordinal,
                            nullable=True,
                        )
                        for ordinal, (column, dtype) in enumerate(frame.schema.items())
                    ],
                    row_count=frame.height,
                )
            )
        return tables

    def _table_names(self) -> list[str]:
        if self.kind is SourceKind.EXCEL:
            if self._sheet_names is None:
                self._sheet_names = _excel_sheet_names(self._path)
            return list(self._sheet_names)
        return [table_name_from_path(self._path)]

    def _frame(self, table: str) -> pl.DataFrame:
        if table not in self._frames:
            if table not in self._table_names():
                raise AdapterError(f"unknown table {table!r} in {self._path.name}")
            self._frames[table] = self._load(table)
        return self._frames[table]

    def _load(self, table: str) -> pl.DataFrame:
        try:
            if self.kind is SourceKind.CSV:
                return pl.read_csv(
                    self._path,
                    infer_schema_length=10_000,
                    try_parse_dates=False,
                    encoding="utf8-lossy",
                )
            if self.kind is SourceKind.PARQUET:
                return pl.read_parquet(self._path)
            return _read_excel_sheet(self._path, table)
        except AdapterError:
            raise
        except Exception as exc:  # polars raises several backend-specific errors
            raise AdapterError(f"could not read {self._path.name}: {exc}") from exc

    # ----------------------------------------------------------------- access

    def sample(self, table: str, limit: int = 5000) -> pl.DataFrame:
        if limit <= 0:
            raise ValueError("limit must be positive")
        return self._frame(table).head(limit)

    def row_count(self, table: str) -> int | None:
        return self._frame(table).height

    def close(self) -> None:
        self._frames.clear()


def _read_excel_sheet(path: Path, sheet: str) -> pl.DataFrame:
    raw = pl.read_excel(path, sheet_name=sheet, has_header=False)
    header_index = detect_header_row(raw)
    if header_index is None:
        return raw
    width = raw.width
    header_values = ["" if value is None else str(value) for value in raw.row(header_index)]
    data = raw.slice(header_index + 1)
    body = data.rename(dict(zip(data.columns, sanitize_headers(header_values, width), strict=True)))
    return pl.DataFrame({name: _infer_column(body, name) for name in body.columns})


def _infer_column(frame: pl.DataFrame, name: str) -> pl.Series:
    """Narrow a string column back to integers when every value allows it.

    Excel columns arrive as text because the header row is part of the column.
    Dates and decimals are deliberately left as text for the cleaning stage to
    interpret with review.
    """
    series = frame[name]
    if series.dtype != pl.Utf8:
        return series
    text = series.str.strip_chars()
    candidate = text.cast(pl.Int64, strict=False)
    failed = text.is_not_null() & candidate.is_null()
    if bool(failed.any()):
        return series
    return candidate.alias(name)


def _excel_sheet_names(path: Path) -> list[str]:
    try:
        import fastexcel
    except ImportError as exc:  # pragma: no cover - dependency is declared
        raise AdapterError("reading Excel files requires the 'fastexcel' package") from exc
    try:
        reader = fastexcel.read_excel(path)
        return list(reader.sheet_names)
    except Exception as exc:  # backend errors are opaque
        raise AdapterError(f"could not list sheets in {path.name}: {exc}") from exc


def _kind_from_suffix(path: Path) -> SourceKind:
    suffix = path.suffix.lower()
    if suffix == ".csv":
        return SourceKind.CSV
    if suffix in {".parquet", ".pq"}:
        return SourceKind.PARQUET
    if suffix in _EXCEL_SUFFIXES:
        return SourceKind.EXCEL
    raise UnsupportedSourceError(f"no file adapter for suffix {suffix!r}")
