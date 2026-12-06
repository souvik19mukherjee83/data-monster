from __future__ import annotations

import pytest

from data_monster.query import QueryRejected, guard_sql, referenced_tables

TABLES = {"orders", "customers"}


def test_select_is_allowed_and_limited() -> None:
    guarded = guard_sql("SELECT * FROM orders", allowed_tables=TABLES, max_rows=25)
    assert guarded.upper().endswith("LIMIT 25")
    assert referenced_tables(guarded) == {"orders"}


def test_existing_limit_is_replaced_with_the_hard_cap() -> None:
    guarded = guard_sql("SELECT * FROM orders LIMIT 1000000", allowed_tables=TABLES, max_rows=50)
    assert guarded.upper().endswith("LIMIT 50")


def test_smaller_user_limit_is_preserved() -> None:
    guarded = guard_sql("SELECT * FROM orders LIMIT 5", allowed_tables=TABLES, max_rows=50)
    assert guarded.upper().endswith("LIMIT 5")


def test_join_and_cte_are_allowed() -> None:
    sql = (
        "WITH paid AS (SELECT * FROM orders WHERE status = 'paid') "
        "SELECT c.country, COUNT(*) AS n FROM paid p "
        "JOIN customers c ON c.customer_id = p.customer_id GROUP BY 1"
    )
    guarded = guard_sql(sql, allowed_tables=TABLES)
    assert referenced_tables(guarded) == {"orders", "customers"}


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM orders",
        "UPDATE orders SET amount = 0",
        "DROP TABLE orders",
        "CREATE TABLE x AS SELECT * FROM orders",
        "INSERT INTO orders SELECT * FROM orders",
        "SELECT * FROM orders; SELECT * FROM customers",
        "PRAGMA database_list",
        "ATTACH 'other.db' AS other",
        "SELECT * FROM read_csv('C:/Windows/win.ini')",
        "SELECT * FROM read_parquet('s3://bucket/secret.parquet')",
        "SELECT * FROM unknown_table",
        "SELECT * FROM other.orders",
    ],
)
def test_unsafe_sql_is_rejected(sql: str) -> None:
    with pytest.raises(QueryRejected):
        guard_sql(sql, allowed_tables=TABLES)


def test_empty_sql_is_rejected() -> None:
    with pytest.raises(QueryRejected):
        guard_sql("   ", allowed_tables=TABLES)


def test_select_into_is_rejected() -> None:
    with pytest.raises(QueryRejected):
        guard_sql("SELECT * INTO stolen FROM orders", allowed_tables=TABLES)
