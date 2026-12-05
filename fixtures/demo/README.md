# Demo fixtures

Synthetic data only. Never commit real customer data.

## Messy commerce database

`src/data_monster/demo/` generates a deterministic "messy commerce" dataset and
loads it into PostgreSQL:

```bash
uv run datamonster-demo-seed        # recreate schema `commerce` and load it
uv run datamonster-demo-seed --no-reset
uv run datamonster-demo-seed --dsn postgresql://user:pass@host:5432/db
```

The schema (`src/data_monster/demo/schema.sql`) is the kind of source Data
Monster must cope with:

| Table | Why it is here |
| --- | --- |
| `customers` | duplicated ids and emails, whitespace, mixed date formats, null tokens, PII |
| `orders` | numbers and dates as text, currency symbols, thousands separators, orphaned customer ids |
| `order_items` | duplicated lines, mixed-case SKUs, quantities and discounts as text |
| `products` | duplicated SKUs with casing differences, inconsistent categories, prompt-injection payload |
| `web_events` | append-only event stream with a real primary key (CDC candidate) |
| `exchange_rates` | clean, typed reference table for contrast |
| `legacy_notes` | empty table, to test profiling zero rows |

Generation is reproducible for a given seed and day, and contains no real
people, companies, or network identifiers.

## Live-change simulator

```bash
uv run datamonster-demo-simulate --interval 3 --iterations 20
```

Each tick:

- inserts 1–3 `web_events`;
- updates one order **without touching any timestamp** (only a hash sees it);
- usually bumps `customers.updated_at` (watermark tier);
- sometimes inserts a new messy customer;
- sometimes deletes the oldest event (deletion detection).

Later fixtures will add Excel workbooks (multiple sheets, a title row above the
header, a totals row) and CSV/Parquet files with encoding issues.
