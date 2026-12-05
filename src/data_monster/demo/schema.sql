-- Demo source schema: deliberately messy, never cleaned in place.
--
-- Everything here mimics a real operational database that was grown over
-- years: text columns holding numbers and dates, null tokens spelled out as
-- words, duplicated business keys, orphaned foreign keys, and no constraints.
-- Data Monster must profile it, propose cleaning, and never mutate it.

create schema if not exists commerce;

-- Dirty CRM export. No primary key on purpose: `customer_id` repeats.
create table commerce.customers (
    customer_id       text,
    full_name         text,
    email             text,
    phone             text,
    country           text,
    signup_date       text,
    marketing_opt_in  text,
    updated_at        timestamptz
);

comment on table commerce.customers is
    'CRM export with duplicated ids, mixed date formats and null tokens.';

-- Orders stored before the team had a numeric type. Amount is free text.
create table commerce.orders (
    order_ref    text,
    customer_id  text,
    ordered_at   text,
    amount       text,
    currency     text,
    status       text,
    items_count  text
);

comment on table commerce.orders is
    'Order header export. Amounts may contain currency symbols or thousands separators.';

-- Order lines, with duplicated rows and quantities stored as text.
create table commerce.order_items (
    order_ref   text,
    sku         text,
    quantity    text,
    unit_price  text,
    discount    text
);

-- Product catalogue. `sku` is duplicated with different casing on purpose.
create table commerce.products (
    sku           text,
    product_name  text,
    category      text,
    description   text,
    list_price    numeric(10, 2),
    in_stock      integer,
    discontinued  text,
    updated_at    timestamptz
);

comment on table commerce.products is
    'Product catalogue, including a description that tries to inject instructions.';

-- Append-only event stream with a real primary key: the best CDC candidate.
create table commerce.web_events (
    event_id      uuid primary key,
    session_id    text not null,
    event_type    text not null,
    occurred_at   timestamptz not null,
    page_url      text,
    device        text,
    revenue_cents integer
);

create index web_events_occurred_at_idx on commerce.web_events (occurred_at);

-- Clean, typed reference data: the contrast case for profiling and queries.
create table commerce.exchange_rates (
    rate_date      date         not null,
    base_currency  char(3)      not null,
    quote_currency char(3)      not null,
    rate           numeric(12, 6) not null,
    primary key (rate_date, base_currency, quote_currency)
);

-- Empty table, used to test profiling a source object with zero rows.
create table commerce.legacy_notes (
    note_id     text,
    body        text,
    created_at  text
);
