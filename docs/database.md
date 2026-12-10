# Database

Two logical databases on one PostgreSQL instance (separate by name only, same server):

- `vietful` - owned by the emulator, tables created by its SQLAlchemy models.
- `cdms` - owned by the CDMS. Four tables; reference DDL in [db/schema.sql](../db/schema.sql).

## Tables

### products

Current state, one row per `partner_sku`. `partner_sku` carries a UNIQUE constraint - that
constraint is what makes the whole design safe under concurrency: two workers ingesting the
same new product at the same time cannot both insert it.

Business columns mirror the Vietful ProductDto (sku, product_name, asset_type, color, size,
description, is_active, plus `units` and `categories` as JSON since they are nested lists).
`partnerSKU` is nullable in Vietful; the emulator falls back to `sku`, and CDMS stores the
same effective value.

Provenance columns:

- `source` - which mechanism last wrote the row (`poll`, `webhook`, `excel`).
- `content_hash` - SHA-256 of the business fields; compared on every ingestion to decide
  whether anything actually changed.
- `version` - incremented on every accepted change.
- `source_updated_at` - `occurredAt` from the webhook, when present. Used to reject
  out-of-order (late) deliveries.
- `first_seen_at` / `last_changed_at` - server-side timestamps.

### product_changes

Append-only history, one row per accepted change. The composite unique constraint
`(partner_sku, content_hash)` is the backstop for races: if two paths both try to record the
same content for the same product, only one insert succeeds.

`payload` keeps the full stored snapshot so a change row can be replayed or inspected without
joining back to products.

### ingestion_events

Audit log of every ingestion attempt, including ones that stored nothing. `status` is one of
`stored`, `unchanged`, `duplicate`, `stale`, `invalid`, `error`. `event_id` (webhook only) is
unique, which is how a redelivered webhook is detected: the second attempt tries to insert a
row with an event_id that already exists.

### sync_runs

One row per poll cycle with counters (pages fetched, events seen, events stored) and a final
`status` of `ok` or `failed` plus the error text. This is what makes a poll survivable: a
failed cycle is visible in the table and the next cycle just runs again.

## Choices worth explaining

- **JSON columns for units/categories** instead of join tables. The data is read-only from
  CDMS's point of view (we never query inside categories), and the payload is stored as a
  snapshot anyway. Normalising them would add joins without buying anything.
- **Hash stored on the product row, not derived on demand.** Dedupe needs the previous hash
  at decision time; recomputing from the current row would work but keeps the comparison
  implicit. The explicit column also allows the index used by "has this content been seen"
  checks.
- **TIMESTAMPTZ everywhere.** The first version of this code hit the classic bug where sqlite
  returns naive datetimes and comparing them with timezone-aware ones throws; using
  timezone-aware columns (and a normalisation helper) avoids the whole class of problem.
- **No foreign keys between products and product_changes.** They are append-only logs keyed
  by partner_sku; a FK would only create lock contention for no integrity benefit we need.