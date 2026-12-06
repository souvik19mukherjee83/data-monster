"""Validate and normalise read-only analytical SQL.

The guard is deliberately allowlist-first: exactly one SELECT (or UNION of
SELECTs), only tables the session registered, no DDL/DML, no filesystem or
network functions, and a hard row limit. It runs before every execution.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable

import sqlglot
from sqlglot import exp


class QueryRejected(ValueError):
    """Raised when SQL fails a guard rule. The message is user-facing."""


#: Functions that read files, open network connections, or change the engine.
FORBIDDEN_FUNCTIONS = frozenset(
    {
        "attach",
        "copy",
        "detach",
        "duckdb_extension_load",
        "export_database",
        "glob",
        "httpfs",
        "import_database",
        "install",
        "load",
        "postgres_scan",
        "postgres_query",
        "mysql_scan",
        "mysql_query",
        "read_blob",
        "read_csv",
        "read_csv_auto",
        "read_json",
        "read_json_auto",
        "read_ndjson",
        "read_parquet",
        "read_text",
        "sqlite_scan",
        "sqlite_query",
        "sniff_csv",
    }
)

_FORBIDDEN_NODES = tuple(
    node
    for name in (
        "Alter",
        "Attach",
        "Command",
        "Commit",
        "Copy",
        "Create",
        "Delete",
        "Detach",
        "Drop",
        "Export",
        "Grant",
        "Import",
        "Insert",
        "Into",
        "LoadData",
        "Merge",
        "Pragma",
        "Rollback",
        "Set",
        "Transaction",
        "TruncateTable",
        "Update",
        "Use",
    )
    if (node := getattr(exp, name, None)) is not None
)


def _cte_names(expression: exp.Expression) -> set[str]:
    return {
        cte.alias_or_name.casefold() for cte in expression.find_all(exp.CTE) if cte.alias_or_name
    }


def _table_name(table: exp.Table) -> str:
    name = table.name
    if table.db and table.db.casefold() not in {"main", "memory"}:
        return f"{table.db}.{name}"
    return name


def _function_name(node: exp.Expression) -> str | None:
    if isinstance(node, exp.Anonymous):
        return node.name
    if isinstance(node, exp.Func):
        return node.sql_name()
    return None


def guard_sql(
    sql: str,
    *,
    allowed_tables: Collection[str],
    max_rows: int = 1_000,
    dialect: str = "duckdb",
) -> str:
    """Return normalised SQL or raise :class:`QueryRejected`.

    ``allowed_tables`` is the exact set of table names a session registered.
    """

    if not sql or not sql.strip():
        raise QueryRejected("query is empty")
    if max_rows < 1:
        raise QueryRejected("max_rows must be positive")

    try:
        statements = sqlglot.parse(sql, read=dialect)
    except sqlglot.errors.ParseError as exc:
        raise QueryRejected(f"could not parse SQL: {exc}") from exc

    statements = [statement for statement in statements if statement is not None]
    if len(statements) != 1:
        raise QueryRejected("exactly one statement is allowed")

    expression = statements[0]
    if not isinstance(expression, (exp.Select, exp.Union)):
        raise QueryRejected("only SELECT queries are allowed")

    for node in expression.walk():
        if isinstance(node, _FORBIDDEN_NODES):
            raise QueryRejected(f"{node.key} is not allowed")

    allowed = {name.casefold() for name in allowed_tables}
    ctes = _cte_names(expression)

    for node in expression.walk():
        name = _function_name(node)
        if name and name.casefold() in FORBIDDEN_FUNCTIONS:
            raise QueryRejected(f"function {name!r} is not allowed")

    for table in expression.find_all(exp.Table):
        name = _table_name(table)
        if name.casefold() in ctes:
            continue
        if name.casefold() not in allowed:
            raise QueryRejected(f"table {name!r} is not available; choose from {sorted(allowed)}")

    existing = _limit_value(expression)
    if existing is None or existing > max_rows:
        expression = expression.limit(max_rows)
    return expression.sql(dialect=dialect)


def _limit_value(expression: exp.Expression) -> int | None:
    limit = expression.args.get("limit")
    if limit is None:
        return None
    value = limit.expression
    if isinstance(value, exp.Literal) and value.is_int:
        try:
            return int(value.this)
        except (TypeError, ValueError):
            return None
    return None


def referenced_tables(sql: str, *, dialect: str = "duckdb") -> set[str]:
    """Return the base tables a query reads, excluding CTE aliases."""

    try:
        expression = sqlglot.parse_one(sql, read=dialect)
    except sqlglot.errors.ParseError:
        return set()
    ctes = _cte_names(expression)
    return {
        _table_name(table)
        for table in expression.find_all(exp.Table)
        if _table_name(table).casefold() not in ctes
    }


def forbidden_function_names(expression: exp.Expression) -> Iterable[str]:
    for node in expression.walk():
        name = _function_name(node)
        if name and name.casefold() in FORBIDDEN_FUNCTIONS:
            yield name


__all__ = [
    "FORBIDDEN_FUNCTIONS",
    "QueryRejected",
    "forbidden_function_names",
    "guard_sql",
    "referenced_tables",
]
