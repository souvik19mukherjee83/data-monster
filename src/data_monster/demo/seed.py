"""Load the messy-commerce demo dataset into PostgreSQL.

Usage::

    datamonster-demo-seed                 # recreate the demo schema and load
    datamonster-demo-seed --no-reset      # append another copy of the data
    datamonster-demo-seed --dsn postgresql://user:pass@host:5432/db

The demo schema is a stand-in for a customer's source database. Data Monster
reads it; the seed script is the only thing that writes to it.
"""

from __future__ import annotations

import argparse
import importlib.resources
from collections.abc import Sequence

import psycopg
from sqlalchemy.engine import URL, make_url

from data_monster.core.config import get_settings
from data_monster.demo.dataset import COLUMNS, Dataset, build_dataset

SCHEMA = "commerce"


def resolve_dsn(explicit: str | None = None) -> str:
    """Return a libpq DSN, accepting the SQLAlchemy URL used by the app."""

    if explicit:
        return explicit
    url: URL = make_url(get_settings().database_url)
    if url.drivername.startswith("postgresql+"):
        url = url.set(drivername="postgresql")
    return url.render_as_string(hide_password=False)


def schema_sql() -> str:
    return importlib.resources.files("data_monster.demo").joinpath("schema.sql").read_text("utf-8")


def load(conn: psycopg.Connection, dataset: Dataset, *, reset: bool = True) -> dict[str, int]:
    """Create the demo schema and insert every row. Returns per-table counts."""

    if reset:
        conn.execute(f"drop schema if exists {SCHEMA} cascade")
    conn.execute(schema_sql())

    counts: dict[str, int] = {}
    with conn.cursor() as cursor:
        for table, rows in dataset.tables().items():
            columns = COLUMNS[table]
            placeholders = ", ".join(["%s"] * len(columns))
            statement = (
                f"insert into {SCHEMA}.{table} ({', '.join(columns)}) values ({placeholders})"
            )
            if rows:
                cursor.executemany(statement, rows)
            counts[table] = len(rows)
    return counts


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dsn", help="PostgreSQL DSN; defaults to DATAMONSTER_DATABASE_URL.")
    parser.add_argument(
        "--no-reset",
        dest="reset",
        action="store_false",
        help="Keep the existing demo schema and append the dataset again.",
    )
    parser.add_argument("--seed", type=int, help="Random seed for the generated values.")
    args = parser.parse_args(argv)

    dsn = resolve_dsn(args.dsn)
    dataset = build_dataset(seed=args.seed) if args.seed is not None else build_dataset()

    with psycopg.connect(dsn) as conn:
        counts = load(conn, dataset, reset=args.reset)

    print(f"Loaded demo data into schema '{SCHEMA}' at {dsn.rsplit('@', 1)[-1]}")
    for table, count in counts.items():
        print(f"  {SCHEMA}.{table:<16} {count:>6} rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
