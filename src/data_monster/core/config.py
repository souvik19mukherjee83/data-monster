"""Application settings loaded from environment variables."""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="DATAMONSTER_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    environment: str = "development"
    log_level: str = "INFO"

    database_url: str = (
        "postgresql+psycopg://datamonster:datamonster@localhost:55432/datamonster"
    )
    redis_url: str = "redis://localhost:6379/0"

    s3_endpoint: str = "http://localhost:9000"
    s3_access_key: str = "datamonster"
    s3_secret_key: str = "datamonster12345"
    s3_bucket: str = "data-monster"

    llm_gateway_url: str = "http://localhost:4000"
    llm_gateway_key: str = "sk-local-change-me"


@lru_cache
def get_settings() -> Settings:
    return Settings()
