"""Pick the most precise change-detection strategy a source can support.

The ladder is: CDC, then watermarks, then content hashing, then row-count and
sample statistics, then a full re-profile. Choosing the *achievable* rung and
reporting its fidelity is more useful than claiming exact freshness for a
source that cannot provide it.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from data_monster.connectors.models import Capabilities, MonitoringMode

Fidelity = Literal["exact", "high", "approximate"]

CDC_INTERVAL = 30
WATERMARK_INTERVAL = 300
HASH_INTERVAL = 60
STATS_INTERVAL = 900
REPROFILE_INTERVAL = 3600


class MonitoringPlan(BaseModel):
    """How a source will be watched, and how much trust that warrants."""

    mode: MonitoringMode
    fidelity: Fidelity
    interval_seconds: int
    reason: str
    warnings: list[str] = Field(default_factory=list)


def choose_monitoring(capabilities: Capabilities) -> MonitoringPlan:
    """Return the strongest monitoring plan the source can actually deliver."""
    warnings: list[str] = []

    if capabilities.cdc:
        method = capabilities.cdc_method or "change data capture"
        return MonitoringPlan(
            mode=MonitoringMode.CDC,
            fidelity="exact",
            interval_seconds=CDC_INTERVAL,
            reason=f"{method} is available, so every committed change is observable",
        )

    if capabilities.watermark_columns:
        sample = ", ".join(capabilities.watermark_columns[:3])
        warnings.append(
            "watermarks miss in-place edits to rows that do not touch the watermark column"
        )
        return MonitoringPlan(
            mode=MonitoringMode.WATERMARK,
            fidelity="high",
            interval_seconds=WATERMARK_INTERVAL,
            reason=f"watermark columns detected: {sample}",
            warnings=warnings,
        )

    if not capabilities.query_pushdown:
        return MonitoringPlan(
            mode=MonitoringMode.HASH,
            fidelity="exact",
            interval_seconds=HASH_INTERVAL,
            reason="file-backed source: each check re-reads and hashes the snapshot",
        )

    if capabilities.row_counts and capabilities.sampling:
        warnings.append(
            "row counts and samples can miss in-place updates and value edits without CDC"
        )
        return MonitoringPlan(
            mode=MonitoringMode.STATS,
            fidelity="approximate",
            interval_seconds=STATS_INTERVAL,
            reason="no CDC or watermark available; monitoring counts and sample statistics",
            warnings=warnings,
        )

    if capabilities.sampling:
        return MonitoringPlan(
            mode=MonitoringMode.HASH,
            fidelity="high",
            interval_seconds=HASH_INTERVAL,
            reason="no CDC, watermark, or reliable row counts; hashing table contents",
            warnings=warnings,
        )

    warnings.append("source exposes no sampling; only structural metadata can be checked")
    return MonitoringPlan(
        mode=MonitoringMode.FULL_REPROFILE,
        fidelity="approximate",
        interval_seconds=REPROFILE_INTERVAL,
        reason="falling back to periodic re-profiling",
        warnings=warnings,
    )
