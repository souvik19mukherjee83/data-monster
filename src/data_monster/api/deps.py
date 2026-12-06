"""Shared dependencies: configuration, metadata, ledger, and object storage.

Each is created once per process and can be overridden in tests with
``app.dependency_overrides``.
"""

from __future__ import annotations

from functools import lru_cache

from data_monster.catalog import CatalogStore
from data_monster.cleaning.ledger import LedgerStore
from data_monster.core.metadata import SourceRegistry
from data_monster.core.objectstore import ObjectStore


@lru_cache
def get_registry() -> SourceRegistry:
    registry = SourceRegistry.from_settings()
    registry.ensure_schema()
    return registry


@lru_cache
def get_ledger() -> LedgerStore:
    ledger = LedgerStore.from_settings()
    ledger.ensure_schema()
    return ledger


@lru_cache
def get_catalog() -> CatalogStore:
    catalog = CatalogStore.from_settings()
    catalog.ensure_schema()
    return catalog


@lru_cache
def get_object_store() -> ObjectStore:
    store = ObjectStore.from_settings()
    store.ensure_bucket()
    return store
