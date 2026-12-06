"""FastAPI application for Data Monster."""

from __future__ import annotations

from fastapi import FastAPI

from data_monster import __version__
from data_monster.api.routers import catalog, cleaning, health, query, sources

app = FastAPI(
    title="Data Monster API",
    description="Semantic data preparation and grounded question answering.",
    version=__version__,
)

app.include_router(health.router)
app.include_router(sources.router)
app.include_router(cleaning.router)
app.include_router(catalog.router)
app.include_router(query.router)


@app.get("/", tags=["meta"])
async def root() -> dict[str, str]:
    return {
        "name": "Data Monster",
        "tagline": "Tame your data monster.",
        "docs": "/docs",
    }
