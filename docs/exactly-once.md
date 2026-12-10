# Exactly-once storage

The requirement: CDMS stores only *new* data. No old data, no duplicated data, regardless of
how the data arrives (poll, webhook, excel) and regardless of failures or retries.

## What "duplicate" means here

A product is identified by `partner_sku` (Vietful falls back to `sku` when `partnerSKU` is
empty; CDMS mirrors that rule). Two deliveries can collide in four different ways, and each
has its own defence:

| Collision | Defence | Where |
|---|---|---|
| Same webhook delivered twice (redelivery) | unique `event_id` on `ingestion_events`; a replay is rejected before anything is written | `ingestion.ingest()` |
| Same content arriving again through any mechanism | SHA-256 `content_hash` over the business fields, compared against the stored row; equal hash = `unchanged`, nothing written | `compute_content_hash()` |
| Same content racing two workers at the same time | database unique constraints (`products.partner_sku`, `product_changes(partner_sku, content_hash)`); the loser of the race catches `IntegrityError`, rolls back and re-reads the committed state | `ingest()` / `_retry_after_conflict()` |
| An old update arriving after a newer one (out of order) | webhook carries `occurredAt`; if it is older than the stored `source_updated_at` the event is marked `stale` and ignored | `_apply_to_product()` |

## The content hash

Only business fields take part in the hash: sku, partner_sku, product_name, asset_type,
has_serial, has_expiration, color, size, description, is_active, units, categories.
Timestamps and provenance (source, version) are excluded on purpose - otherwise every poll
would look like a change and the "unchanged" case would never trigger.

The hash is computed over a canonical JSON serialisation (`sort_keys=True`), so key order in
the incoming payload does not matter.

## Transaction boundaries

Each ingestion runs inside one transaction: product row update/insert + change-history row +
audit row are committed together or not at all. A crash mid-ingestion therefore leaves either
the old state or the new state, never a half-applied change.

On `IntegrityError` the session is rolled back and the ingestion is retried once against the
state the conflicting worker committed. If that worker had recorded the same `event_id`, the
retry returns `duplicate`.

## Known trade-offs

- **Reverts are treated as known states.** If a product goes A -> B -> A, the second arrival
  of A moves the product row back to state A (version is bumped) but records no new change
  row, because `(partner_sku, content_hash)` is already in the history. The ingestion is
  reported as `stored` with a "revert to previously recorded state" note. If full revert
  history were required the constraint would move to `(partner_sku, content_hash, version)`.
- **Polling has no ordering information.** The Vietful list API does not expose per-product
  timestamps, so the out-of-order protection only applies to the webhook path (which carries
  `occurredAt`). Excel rows likewise carry no timestamp and are always applied as "current
  truth" when their content differs from what is stored.
- **Webhook loss after retries.** Vietful's notifier retries a failing delivery a bounded
  number of times. If CDMS is down for longer than that, the webhook is lost - but the next
  scheduled sweep re-reads the full list and stores the product anyway. The webhook path
  optimises latency; correctness does not depend on it.

## Audit trail

Every ingestion attempt (including replays and stale events, minus the second row for a
replay which would violate the unique event_id) is written to `ingestion_events` with a
status: `stored`, `unchanged`, `duplicate`, `stale`, `invalid`. Accepted changes also append
to `product_changes` (append-only history). `GET /api/ingestions` exposes the log for
inspection during demos and verification runs.