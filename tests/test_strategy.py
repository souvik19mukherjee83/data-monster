from __future__ import annotations

from data_monster.checker.strategy import choose_monitoring
from data_monster.connectors.models import Capabilities, MonitoringMode


def test_cdc_wins_when_available() -> None:
    plan = choose_monitoring(Capabilities(cdc=True, cdc_method="logical_replication"))
    assert plan.mode is MonitoringMode.CDC
    assert plan.fidelity == "exact"
    assert "logical_replication" in plan.reason


def test_watermarks_are_preferred_over_statistics() -> None:
    plan = choose_monitoring(Capabilities(watermark_columns=["orders.updated_at"]))
    assert plan.mode is MonitoringMode.WATERMARK
    assert plan.fidelity == "high"
    assert "orders.updated_at" in plan.reason
    assert plan.warnings


def test_file_sources_use_exact_hashing() -> None:
    plan = choose_monitoring(Capabilities(query_pushdown=False, exact_row_count=True))
    assert plan.mode is MonitoringMode.HASH
    assert plan.fidelity == "exact"


def test_statistics_are_marked_approximate() -> None:
    plan = choose_monitoring(Capabilities(row_counts=True, sampling=True))
    assert plan.mode is MonitoringMode.STATS
    assert plan.fidelity == "approximate"
    assert plan.warnings


def test_sampling_without_counts_falls_back_to_hash() -> None:
    plan = choose_monitoring(Capabilities(row_counts=False, sampling=True))
    assert plan.mode is MonitoringMode.HASH
    assert plan.fidelity == "high"


def test_no_capabilities_falls_back_to_reprofile() -> None:
    plan = choose_monitoring(Capabilities(row_counts=False, sampling=False))
    assert plan.mode is MonitoringMode.FULL_REPROFILE
    assert plan.fidelity == "approximate"
    assert plan.warnings
