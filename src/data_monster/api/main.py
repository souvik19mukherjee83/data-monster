"""FastAPI application for Data Monster."""

from __future__ import annotations

from fastapi import FastAPI
from pydantic import BaseModel

from data_monster import __version__
from data_monster.core.config import get_settings

settings = get_settings()

app = FastAPI(
    title="Data Monster API",
    description="Semantic data preparation and grounded question answering.",
    version=__version__,
)


class HealthResponse(BaseModel):
    status: str
    service: str
    version: str
    environment: str


@app.get("/", tags=["meta"])
async def root() -> dict[str, str]:
    return {
        "name": "Data Monster",
        "tagline": "Tame your data monster.",
        "docs": "/docs",
    }


@app.get("/health/live", response_model=HealthResponse, tags=["health"])
async def live() -> HealthResponse:
    return HealthResponse(
        status="ok",
        service="data-monster-api",
        version=__version__,
        environment=settings.environment,
    )


@app.get("/health/ready", response_model=HealthResponse, tags=["health"])
async def ready() -> HealthResponse:
    # TODO: check Postgres, Redis, object storage, and the LLM gateway.
    return HealthResponse(
        status="ok",
        service="data-monster-api",
        version=__version__,
        environment=settings.environment,
    )
