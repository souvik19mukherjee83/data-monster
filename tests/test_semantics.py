from __future__ import annotations

from datetime import date, datetime

import polars as pl

from data_monster.profiling import profile_frame
from data_monster.semantics import EvidenceSource, SemanticType, classify_table


def sample_frame() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "customer_id": ["C1", "C2", "C3", "C4"],
            "email": ["a@example.com", "b@example.com", "c@example.com", "d@example.com"],
            "phone": [
                "+1 555 010 0001",
                "+1 555 010 0002",
                "+1 555 010 0003",
                "+1 555 010 0004",
            ],
            "country": ["CA", "US", "GB", "DE"],
            "full_name": ["Ada Lovelace", "Alan Turing", "Grace Hopper", "Edsger Dijkstra"],
            "website": [
                "https://example.com/a",
                "https://example.com/b",
                "https://example.com/c",
                "https://example.com/d",
            ],
            "status": ["paid", "paid", "pending", "refunded"],
            "currency": ["USD", "USD", "EUR", "USD"],
            "amount": [12.5, 99.0, 4.25, 18.0],
            "quantity": [1, 2, 1, 3],
            "is_active": [True, False, True, True],
            "signup_date": [date(2024, 1, 1)] * 4,
            "updated_at": [datetime(2024, 1, 1, 9, 30)] * 4,
            "notes": ["first", "second", "third", "fourth"],
        }
    )


def classify():
    frame = sample_frame()
    profile = profile_frame(frame, "customers")
    return classify_table(frame, profile, source_id="src", snapshot_key="curated/x.parquet")


def test_classifies_names_values_and_dtypes() -> None:
    catalog = classify()
    types = {column.name: column.semantic_type for column in catalog.columns}

    assert types["customer_id"] is SemanticType.IDENTIFIER
    assert types["email"] is SemanticType.EMAIL
    assert types["phone"] is SemanticType.PHONE
    assert types["country"] is SemanticType.COUNTRY_CODE
    assert types["full_name"] is SemanticType.NAME
    assert types["website"] is SemanticType.URL
    assert types["status"] is SemanticType.STATUS
    assert types["currency"] is SemanticType.CURRENCY_CODE
    assert types["amount"] is SemanticType.CURRENCY
    assert types["quantity"] is SemanticType.QUANTITY
    assert types["is_active"] is SemanticType.BOOLEAN
    assert types["signup_date"] is SemanticType.DATE
    assert types["updated_at"] is SemanticType.DATETIME
    assert types["notes"] is SemanticType.TEXT


def test_records_evidence_confidence_and_flags() -> None:
    catalog = classify()
    email = catalog.column("email")
    assert email.confidence >= 0.9
    assert any(item.source is EvidenceSource.VALUES for item in email.evidence)
    assert email.is_pii

    amount = catalog.column("amount")
    assert amount.is_metric
    assert not amount.is_dimension

    status = catalog.column("status")
    assert status.is_dimension

    assert catalog.column("updated_at").is_time


def test_names_the_likely_primary_key() -> None:
    catalog = classify()
    assert catalog.primary_key == "customer_id"


def test_low_confidence_columns_are_flagged_for_review() -> None:
    catalog = classify()
    assert any("low-confidence" in note for note in catalog.notes)
    assert any("PII" in note for note in catalog.notes)
