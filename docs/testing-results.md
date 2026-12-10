# Verification results

Recorded from a full verification run on 2026-12-10 against a local stack: postgres 16 (native Windows
install), vietful emulator on :8001 with 200 seeded products, CDMS on :8000 with a 120s poll
interval.

## Bootstrap

On CDMS start the bootstrap sweep fetched 2 pages and stored 200 products (the seeded set),
all recorded through the poll path. Later sweeps reported `events_stored = 0` - unchanged
content is recognised by content hash and skipped, so repeated sweeps store nothing twice.

## Concurrency check

All three mechanisms run at the same time: a 200-event webhook burst at concurrency 20, an
Excel upload, and 3 concurrent manual syncs. Five `SHARED-*` partner_skus are written by
both the webhook burst and the Excel file, so the mechanisms contend on the same keys.

| Metric | Value |
|---|---|
| webhook events sent | 200 (20 of them replayed eventIds) |
| excel rows sent | 100 (10 exact duplicates inside the file) |
| concurrent sync runs | 3 |
| products in CDMS at end | 465 |
| duplicate partner_skus | 0 |
| wall clock | 5.488 s |

The 465 breaks down exactly: 200 bootstrap + 175 unique webhook products + 5 shared
webhook/excel products + 85 unique excel rows. Nothing double-stored, nothing lost.
Audit log counts by source at the end of the run: poll 800 attempts, webhook 180, excel 90.

## Fault injection and recovery

1. Failure window opened on Vietful (`mode=500`), then `POST /api/sync/run`. The run
   finished with `status = failed`, error `HTTP 500 from /api/v1/Products` (3 internal
   retries with backoff; CDMS did not crash and the scheduler kept running).
2. Failure window reset, sweep triggered again: `status = ok`.
3. A second sweep right after: also `ok` with `events_seen = 200, events_stored = 0` -
   recovery is idempotent and no duplicates appeared.
4. `GET /api/health` at that point: `{"status": "ok", "database": "ok", "vietful": "ok",
   "scheduler_running": true, "products_stored": 465}`.

## Webhook end-to-end

CDMS registered itself as a webhook subscriber on startup. `POST
/api/v1/test/generate?count=5&seed=42` on Vietful created 5 products and pushed 5 webhooks;
CDMS stored all 5 with `source = webhook` (product count then 470).

## Caveats

- Verification ran natively (postgres + uvicorn on the dev machine) rather than through
  `docker compose`, because the dev machine had no docker runtime at the time. The compose
  file uses the same images and env vars as the native run, but the compose path itself has
  not been executed end to end.
- Product content is faker-generated, as the test paper requires; the concurrency payloads
  use synthetic SPK/XLS-prefixed skus so they can be told apart in queries.