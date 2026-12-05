from __future__ import annotations

from datetime import UTC, datetime

from data_monster.demo import COLUMNS, build_dataset
from data_monster.demo.dataset import INJECTION_PAYLOAD

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)


def test_generation_is_reproducible() -> None:
    first = build_dataset(seed=7, now=NOW)
    second = build_dataset(seed=7, now=NOW)

    assert first == second
    assert first != build_dataset(seed=8, now=NOW)


def test_every_row_matches_its_column_list() -> None:
    dataset = build_dataset(now=NOW)

    for table, rows in dataset.tables().items():
        columns = COLUMNS[table]
        for row in rows:
            assert len(row) == len(columns), f"{table} row has {len(row)} values"


def test_customers_carry_the_expected_mess() -> None:
    dataset = build_dataset(now=NOW)

    customer_ids = [row[0] for row in dataset.customers]
    emails = [row[2] for row in dataset.customers]

    assert " C003 " in customer_ids
    assert any(str(value).strip().lower() == "c007" for value in customer_ids)
    assert len(emails) != len(set(emails))
    assert "not-an-email" in emails
    assert "ADA.LOVELACE@Example.COM " in emails
    assert any(row[6] in {None, "", "N/A", "unknown"} for row in dataset.customers)


def test_orders_include_orphans_and_unparseable_values() -> None:
    dataset = build_dataset(now=NOW)
    customer_ids = {str(row[0]).strip() for row in dataset.customers}
    order_refs = [row[0] for row in dataset.orders]

    assert len(order_refs) != len(set(order_refs))
    assert any(str(row[1]).strip() not in customer_ids for row in dataset.orders)
    assert any("$" in str(row[3]) for row in dataset.orders)
    assert any(str(row[3]) == "1.299,00" for row in dataset.orders)
    assert any(str(row[2]).endswith("02-30 10:00:00") for row in dataset.orders)


def test_products_contain_a_prompt_injection_attempt() -> None:
    dataset = build_dataset(now=NOW)
    descriptions = [str(row[3]) for row in dataset.products]

    assert INJECTION_PAYLOAD in descriptions


def test_reference_and_event_tables_are_populated() -> None:
    dataset = build_dataset(now=NOW)

    assert len(dataset.web_events) == 400
    assert len(dataset.exchange_rates) == 60
    assert dataset.legacy_notes == []
    assert all(len(str(event[0])) == 36 for event in dataset.web_events)
