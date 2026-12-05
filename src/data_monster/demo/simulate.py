"""Generate live changes in the demo database.

The simulator exercises every monitoring tier: inserts, in-place updates that
do not touch any watermark column, watermark bumps, and deletions.

Usage::

    datamonster-demo-simulate                      # change every 5s, forever
    datamonster-demo-simulate --interval 2 --iterations 20
"""

from __future__ import annotations

import argparse
import random
import time
from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import uuid4

import psycopg

from data_monster.demo.seed import resolve_dsn

SCHEMA = "commerce"


def _insert_web_events(conn: psycopg.Connection, rng: random.Random, now: datetime) -> int:
    count = rng.randrange(1, 4)
    rows = [
        (
            uuid4(),
            f"s-{rng.randrange(1, 5000):05d}",
            rng.choice(("page_view", "add_to_cart", "purchase")),
            now,
            f"/products/{rng.randrange(1, 21)}",
            rng.choice(("web", "mobile", "tablet")),
            rng.randrange(0, 50_000),
        )
        for _ in range(count)
    ]
    with conn.cursor() as cursor:
        cursor.executemany(
            f"insert into {SCHEMA}.web_events "
            "(event_id, session_id, event_type, occurred_at, page_url, device, revenue_cents) "
            "values (%s, %s, %s, %s, %s, %s, %s)",
            rows,
        )
    return count


def _silent_order_update(conn: psycopg.Connection, rng: random.Random) -> str | None:
    """Change an order without touching any timestamp: only a hash can see it."""

    with conn.cursor() as cursor:
        cursor.execute(
            f"update {SCHEMA}.orders set status = %s "
            "where order_ref = (select order_ref from "
            f"{SCHEMA}.orders tablesample bernoulli (5) limit 1) "
            "returning order_ref",
            (rng.choice(("paid", "pending", "refunded", "cancelled")),),
        )
        row = cursor.fetchone()
    return row[0] if row else None


def _watermark_bump(conn: psycopg.Connection, rng: random.Random, now: datetime) -> str | None:
    """Update a customer and bump `updated_at`, visible to watermark checks."""

    with conn.cursor() as cursor:
        cursor.execute(
            f"update {SCHEMA}.customers set marketing_opt_in = %s, updated_at = %s "
            "where customer_id = (select customer_id from "
            f"{SCHEMA}.customers tablesample bernoulli (5) limit 1) "
            "returning customer_id",
            (rng.choice(("yes", "no", "N/A", "")), now),
        )
        row = cursor.fetchone()
    return row[0] if row else None


def _insert_customer(conn: psycopg.Connection, rng: random.Random, now: datetime) -> str:
    customer_id = f"C{rng.randrange(900, 1000):03d}"
    with conn.cursor() as cursor:
        cursor.execute(
            f"insert into {SCHEMA}.customers "
            "(customer_id, full_name, email, phone, country, signup_date, "
            " marketing_opt_in, updated_at) "
            "values (%s, %s, %s, %s, %s, %s, %s, %s)",
            (
                customer_id,
                f"New Customer {rng.randrange(100, 999)}",
                f"new.customer.{rng.randrange(100, 999)}@example.com",
                f"555.{rng.randrange(100, 999)}.{rng.randrange(1000, 9999)}",
                rng.choice(("US", "usa", "N/A", "")),
                now.strftime(rng.choice(("%Y-%m-%d", "%d/%m/%Y", "%B %d, %Y"))),
                rng.choice(("yes", "no", "1", "0", "unknown")),
                now,
            ),
        )
    return customer_id


def _delete_event(conn: psycopg.Connection, now: datetime) -> bool:
    with conn.cursor() as cursor:
        cursor.execute(
            f"delete from {SCHEMA}.web_events where event_id = ("
            f"select event_id from {SCHEMA}.web_events "
            "where occurred_at < %s order by occurred_at limit 1) returning event_id",
            (now,),
        )
        return cursor.fetchone() is not None


def apply_tick(conn: psycopg.Connection, rng: random.Random, now: datetime) -> list[str]:
    """Apply one round of realistic source activity and describe what happened."""

    actions: list[str] = []
    with conn.transaction():
        actions.append(f"inserted {_insert_web_events(conn, rng, now)} web_events")
        order_ref = _silent_order_update(conn, rng)
        if order_ref:
            actions.append(f"updated order {order_ref} without touching timestamps")
        if rng.random() < 0.6:
            customer_id = _watermark_bump(conn, rng, now)
            if customer_id:
                actions.append(f"bumped customers.updated_at for {customer_id}")
        if rng.random() < 0.2:
            actions.append(f"inserted customer {_insert_customer(conn, rng, now)}")
        if rng.random() < 0.2 and _delete_event(conn, now):
            actions.append("deleted the oldest web_event")
    return actions


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dsn", help="PostgreSQL DSN; defaults to DATAMONSTER_DATABASE_URL.")
    parser.add_argument("--interval", type=float, default=5.0, help="Seconds between ticks.")
    parser.add_argument(
        "--iterations", type=int, default=0, help="Number of ticks; 0 means run until stopped."
    )
    parser.add_argument("--seed", type=int, help="Random seed, for reproducible runs.")
    args = parser.parse_args(argv)

    rng = random.Random(args.seed)
    dsn = resolve_dsn(args.dsn)
    tick = 0

    print(f"Simulating live changes against {dsn.rsplit('@', 1)[-1]} every {args.interval}s")
    try:
        with psycopg.connect(dsn) as conn:
            while args.iterations == 0 or tick < args.iterations:
                tick += 1
                now = datetime.now(UTC)
                actions = apply_tick(conn, rng, now)
                print(f"{now:%Y-%m-%dT%H:%M:%SZ} tick {tick}: " + "; ".join(actions), flush=True)
                if args.iterations and tick >= args.iterations:
                    break
                time.sleep(args.interval)
    except KeyboardInterrupt:
        print("Stopped.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
