"""Build semantic catalog entries from curated snapshots."""

from data_monster.catalog.store import CatalogStore, CatalogVersion
from data_monster.profiling import profile_frame
from data_monster.semantics import TableSemantics, classify_table


def build_catalog(
    frame,
    *,
    source_id: str,
    table: str,
    snapshot_key: str,
) -> TableSemantics:
    """Profile and classify one curated snapshot."""

    profile = profile_frame(frame, table)
    return classify_table(frame, profile, source_id=source_id, snapshot_key=snapshot_key)


__all__ = ["CatalogStore", "CatalogVersion", "build_catalog"]
