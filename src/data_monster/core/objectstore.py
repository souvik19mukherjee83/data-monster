"""S3-compatible object storage.

Raw source snapshots and curated outputs live here, addressed by content hash,
so a cleaning run can always be traced back to the exact bytes it read and the
exact bytes it produced.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property
from typing import Any

import boto3
from botocore.client import BaseClient
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from data_monster.core.config import Settings, get_settings


class ObjectStoreError(RuntimeError):
    """Raised when object storage cannot be reached or refuses a request."""


@dataclass
class ObjectStore:
    """Thin, explicit wrapper around one bucket."""

    endpoint: str
    access_key: str
    secret_key: str
    bucket: str
    region: str = "us-east-1"

    @classmethod
    def from_settings(cls, settings: Settings | None = None) -> ObjectStore:
        resolved = settings or get_settings()
        return cls(
            endpoint=resolved.s3_endpoint,
            access_key=resolved.s3_access_key,
            secret_key=resolved.s3_secret_key,
            bucket=resolved.s3_bucket,
        )

    @cached_property
    def client(self) -> BaseClient:
        return boto3.client(
            "s3",
            endpoint_url=self.endpoint,
            aws_access_key_id=self.access_key,
            aws_secret_access_key=self.secret_key,
            region_name=self.region,
            config=Config(s3={"addressing_style": "path"}, retries={"max_attempts": 3}),
        )

    def ensure_bucket(self) -> None:
        try:
            self.client.head_bucket(Bucket=self.bucket)
            return
        except ClientError as exc:
            status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
            if status not in (403, 404):
                raise ObjectStoreError(f"cannot check bucket {self.bucket!r}: {exc}") from exc
        try:
            self.client.create_bucket(Bucket=self.bucket)
        except (BotoCoreError, ClientError) as exc:
            raise ObjectStoreError(f"cannot create bucket {self.bucket!r}: {exc}") from exc

    def put(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        try:
            self.client.put_object(Bucket=self.bucket, Key=key, Body=data, ContentType=content_type)
        except (BotoCoreError, ClientError) as exc:
            raise ObjectStoreError(f"cannot write {key!r}: {exc}") from exc
        return key

    def get(self, key: str) -> bytes:
        try:
            response: dict[str, Any] = self.client.get_object(Bucket=self.bucket, Key=key)
            return response["Body"].read()
        except (BotoCoreError, ClientError) as exc:
            raise ObjectStoreError(f"cannot read {key!r}: {exc}") from exc

    def exists(self, key: str) -> bool:
        try:
            self.client.head_object(Bucket=self.bucket, Key=key)
            return True
        except ClientError as exc:
            status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
            if status == 404:
                return False
            raise ObjectStoreError(f"cannot stat {key!r}: {exc}") from exc


__all__ = ["ObjectStore", "ObjectStoreError"]
