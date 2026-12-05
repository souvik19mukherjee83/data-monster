"""The adapter contract every source connector implements."""

from __future__ import annotations

from abc import ABC, abstractmethod
from types import TracebackType

import polars as pl

from data_monster.connectors.models import ProbeResult, SourceKind, TableInfo


class AdapterError(RuntimeError):
    """Raised when a source cannot be opened, probed, or read."""


class UnsupportedSourceError(AdapterError):
    """Raised when no adapter is registered for a location."""


class SourceAdapter(ABC):
    """A read-only view over a user-connected source.

    Adapters never mutate the source. They expose the minimum surface the
    platform needs: capabilities, object discovery, bounded sampling, and
    (where the source can do it cheaply) row counts.
    """

    kind: SourceKind

    @abstractmethod
    def probe(self) -> ProbeResult:
        """Inspect the source and report its capabilities."""

    @abstractmethod
    def list_tables(self) -> list[TableInfo]:
        """List queryable objects and their columns."""

    @abstractmethod
    def sample(self, table: str, limit: int = 5000) -> pl.DataFrame:
        """Read at most ``limit`` rows from a table-like object."""

    @abstractmethod
    def row_count(self, table: str) -> int | None:
        """Return a row count, or ``None`` when the source cannot provide one."""

    @abstractmethod
    def close(self) -> None:
        """Release any resources held by the adapter."""

    def __enter__(self) -> SourceAdapter:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()
