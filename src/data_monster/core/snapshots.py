"""Content-addressed Parquet snapshots.

A snapshot is immutable: the key contains the SHA-256 of the Parquet bytes, so
writing the same frame twice cannot create two versions. Reverting a cleaning
run means reading the raw snapshot named in the ledger, not asking the source
again.
"""

from __future__ import annotations

import hashlib
import io
import re
from dataclasses import dataclass

import polars as pl

from data_monster.core.objectstore import ObjectStore

PARQUET_CONTENT_TYPE = "application/vnd.apache.parquet"
_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")


@dataclass(frozen=True)
class SnapshotRef:
    """Where a snapshot lives and what it contains."""

    key: str
    sha256: str
    row_count: int
    column_count: int


def source_id_for(uri: str) -> str:
    """Stable short identifier for a source, safe to use in object keys."""

    return hashlib.sha256(uri.encode("utf-8")).hexdigest()[:16]


def safe_name(value: str) -> str:
    return _UNSAFE.sub("_", value).strip("_")


def write_snapshot(
    frame: pl.DataFrame,
    store: ObjectStore,
    *,
    source_id: str,
    table: str,
    layer: str,
) -> SnapshotRef:
    """Write ``frame`` as Parquet and return its content-addressed reference."""

    if layer not in {"raw", "curated"}:
        raise ValueError(f"unknown snapshot layer {layer!r}")
    buffer = io.BytesIO()
    frame.write_parquet(buffer)
    data = buffer.getvalue()
    digest = hashlib.sha256(data).hexdigest()
    key = f"{layer}/{safe_name(source_id)}/{safe_name(table)}/{digest}.parquet"
    store.put(key, data, content_type=PARQUET_CONTENT_TYPE)
    return SnapshotRef(
        key=key,
        sha256=digest,
        row_count=frame.height,
        column_count=frame.width,
    )


def read_snapshot(store: ObjectStore, key: str) -> pl.DataFrame:
    """Read a snapshot written by :func:`write_snapshot`."""

    return pl.read_parquet(io.BytesIO(store.get(key)))


__all__ = ["SnapshotRef", "read_snapshot", "safe_name", "source_id_for", "write_snapshot"]
