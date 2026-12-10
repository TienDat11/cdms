# Failure handling

The test requires the service to survive failures of the CDMS itself, of Vietful, of the
databases, and of the hosting machine. What each case does:

## Vietful is down or errors

- The poller retries each HTTP call up to `CDMS_HTTP_RETRIES` times with exponential backoff
  and jitter, on 5xx responses and transport errors.
- If retries are exhausted, the sync cycle ends with `status = failed` in `sync_runs` plus
  the error text. The service does not crash, the scheduler stays alive, and the next cycle
  runs on schedule. Because a cycle is a full sweep with dedupe, a failed cycle costs nothing
  except a delayed refresh - the following successful cycle re-reads everything.
- Verified: with a failure window active, a sync run recorded `failed` with
  `HTTP 500 from /api/v1/Products`; after the window closed, the next run was `ok` with no
  duplicates (see testing-results.md).

## Webhook delivery fails

- Vietful's notifier retries each event up to `VIETFUL_WEBHOOK_RETRIES` times with backoff.
- If CDMS answers 500 (its own DB was down, say), Vietful keeps the event queued for retry.
- If Vietful gives up entirely (CDMS down longer than the retry budget), the event is lost -
  but the scheduled sweep re-reads the full product list and stores the change anyway.
  Correctness does not depend on webhooks; they only reduce latency.

## CDMS crashes mid-ingestion

Each ingestion is a single database transaction. A crash between statements leaves either the
old state or the new state, never a half-written product. Whatever was in flight is re-derived
by the next poll sweep, so no data is permanently missed.

## Duplicate concurrent ingestion

Two workers ingesting the same payload at the same time: both may pass the in-memory checks,
but the database unique constraints (`products.partner_sku`, `product_changes` composite key,
`ingestion_events.event_id`) allow only one winner. The loser catches `IntegrityError`, rolls
back, and re-reads the committed state, reporting `duplicate` or `unchanged`. Verified with
four threads ingesting an identical payload (one product, one change row) and with 200
concurrent webhook posts carrying replayed eventIds (zero duplicates).

## Database down

- Ingestion endpoints answer 500 (webhook path tells Vietful to redeliver).
- The health endpoint reports `database: unavailable` and `status: degraded`.
- Nothing is silently dropped: webhook events get redelivered, poll data is re-swept.

## Host machine restarts

- Services run with `restart: unless-stopped` in docker-compose.
- CDMS re-registers its webhook and runs a bootstrap sweep on startup, so a restart is
  self-healing: any changes missed while down are picked up immediately.
- Vietful reseeds only if its database is empty; with a volume-backed postgres its data
  survives restarts too.

## Out-of-order events

A webhook carrying an `occurredAt` older than the stored `source_updated_at` is marked
`stale` and not applied. Polling and excel rows carry no timestamps and are treated as
"current truth" - see the trade-offs section in exactly-once.md.