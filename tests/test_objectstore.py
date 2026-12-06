from __future__ import annotations

import io

import pytest
from botocore.response import StreamingBody
from botocore.stub import Stubber

from data_monster.core.objectstore import ObjectStore, ObjectStoreError


def store() -> ObjectStore:
    return ObjectStore(
        endpoint="http://localhost:9000",
        access_key="test",
        secret_key="test",
        bucket="data-monster",
    )


def test_ensure_bucket_creates_it_when_missing() -> None:
    target = store()
    stubber = Stubber(target.client)
    stubber.add_client_error("head_bucket", service_error_code="404", http_status_code=404)
    stubber.add_response("create_bucket", {}, {"Bucket": "data-monster"})

    with stubber:
        target.ensure_bucket()

    stubber.assert_no_pending_responses()


def test_put_and_get_round_trip() -> None:
    target = store()
    stubber = Stubber(target.client)
    stubber.add_response(
        "put_object",
        {},
        {
            "Bucket": "data-monster",
            "Key": "raw/a.parquet",
            "Body": b"payload",
            "ContentType": "application/vnd.apache.parquet",
        },
    )
    body = StreamingBody(io.BytesIO(b"payload"), 7)
    stubber.add_response(
        "get_object",
        {"Body": body},
        {"Bucket": "data-monster", "Key": "raw/a.parquet"},
    )

    with stubber:
        assert target.put("raw/a.parquet", b"payload", "application/vnd.apache.parquet")
        assert target.get("raw/a.parquet") == b"payload"

    stubber.assert_no_pending_responses()


def test_exists_reports_missing_objects() -> None:
    target = store()
    stubber = Stubber(target.client)
    stubber.add_client_error("head_object", service_error_code="404", http_status_code=404)

    with stubber:
        assert target.exists("missing.parquet") is False


def test_storage_errors_are_wrapped() -> None:
    target = store()
    stubber = Stubber(target.client)
    stubber.add_client_error("get_object", service_error_code="NoSuchKey", http_status_code=404)

    with stubber, pytest.raises(ObjectStoreError, match="cannot read"):
        target.get("missing.parquet")
