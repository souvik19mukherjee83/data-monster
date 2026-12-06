"""Readiness checks that report which dependencies are reachable."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Response, status
from sqlalchemy import text

from data_monster import __version__
from data_monster.api.deps import get_ledger, get_object_store
from data_monster.api.schemas import HealthResponse
from data_monster.core.config import get_settings

router = APIRouter(tags=["health"])


@router.get("/health/live", response_model=HealthResponse)
def live() -> HealthResponse:
    settings = get_settings()
    return HealthResponse(
        status="ok",
        service="data-monster-api",
        version=__version__,
        environment=settings.environment,
    )


@router.get("/health/ready", response_model=HealthResponse)
def ready(response: Response) -> HealthResponse:
    """Check the metadata database and object storage.

    Returns 503 when any dependency is down so orchestrators stop routing to
    this instance.
    """

    checks: dict[str, Any] = {}
    ok = True

    try:
        with get_ledger().engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception as exc:  # noqa: BLE001 - readiness must never raise
        checks["database"] = f"error: {exc}"
        ok = False

    try:
        get_object_store().ensure_bucket()
        checks["object_store"] = "ok"
    except Exception as exc:  # noqa: BLE001
        checks["object_store"] = f"error: {exc}"
        ok = False

    if not ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    settings = get_settings()
    return HealthResponse(
        status="ok" if ok else "degraded",
        service="data-monster-api",
        version=__version__,
        environment=settings.environment,
        checks=checks,
    )
