# Architecture

## Components

```
                 +---------------------+
                 |      Vietful        |   emulated inventory service
                 |   (port 8001)       |   own postgres database "vietful"
                 |                     |
                 |  GET/POST/PUT       |   seeded with faker products
                 |  /api/v1/Products   |   pushes webhooks to subscribers
                 |  WebhookSubscribers |   failure injection endpoint
                 +----------+----------+
        poll (interval)     |      webhook push (on create/update)
                 +----------+----------+
                 |                      |
                 v                      v
        +---------------------+  +---------------------+
        |        CDMS         |  |        CDMS         |
        |     (port 8000)     |  |  POST /api/webhooks |
        |                     |  |      /vietful       |
        |  scheduler (APSchd) |  +----------+----------+
        |  excel upload       |             |
        |  query APIs         |             |
        +----------+----------+             |
                   |                        |
                   v                        v
            +---------------------+  (same ingestion pipeline)
            |     PostgreSQL      |
            |  database "cdms"    |
            |  products           |
            |  product_changes    |
            |  ingestion_events   |
            |  sync_runs          |
            +---------------------+
```

Three processes, one machine, one postgres instance with two databases:

- **vietful** - emulator of the inventory service. It owns its data; CDMS never writes to it.
- **cdms** - the service under test. Owns the `cdms` database.
- **postgres** - shared instance, two logical databases so the emulator and CDMS cannot
  accidentally touch each other's tables.

## Data flow

### 1. Scheduled polling

`services/cdms/app/scheduler.py` runs an APScheduler interval job. Each cycle:

1. Pages through `GET /api/v1/Products` (PageSize from config, default 100).
2. Every item goes through `ingestion.ingest()` with `source="poll"`.
3. The cycle is recorded in `sync_runs` (pages fetched, events seen, events stored, error).

The real Vietful list API offers no "modified since" filter, so a cycle is a full sweep.
That is deliberate: after any downtime the next sweep re-reads everything and the dedupe
logic decides what is actually new. Cost is bounded because unchanged items are compared by
content hash and skipped without writing.

### 2. Webhook callbacks

On startup CDMS calls `POST /api/v1/WebhookSubscribers` on Vietful with its own callback URL
(`CDMS_PUBLIC_BASE_URL + /api/webhooks/vietful`). From then on Vietful pushes an event whenever
a product is created, updated, activated or deactivated.

The receiver validates the payload shape, maps the event name to a change type, and hands the
product data to the same ingestion pipeline with `source="webhook"`. It answers fast:

- `200` for anything processed or safely ignored (stored / unchanged / duplicate / stale),
  so Vietful stops retrying;
- `500` only when CDMS itself failed (e.g. database down), which tells Vietful to redeliver
  later. Redelivery is safe because ingestion is idempotent.

If webhook registration failed at startup (Vietful was down), the scheduler sweep still picks
changes up on the next interval - the webhook path is an optimisation, not a requirement.

### 3. Excel uploads

`POST /api/uploads/excel` accepts a multipart .xlsx file. `excel_io.py` parses it with
openpyxl (read-only mode), tolerates missing optional columns and column order, skips blank
rows, and reports rows without any sku as errors instead of failing the whole file. Each valid
row goes through the ingestion pipeline with `source="excel"`. Rows duplicated inside the same
file are detected before ingestion and counted separately.

The response summarises the batch: total rows, stored, unchanged, duplicates-in-file, invalid,
plus up to 50 error messages.

## Why one ingestion pipeline

All three mechanisms end in `ingestion.ingest()` because the exactly-once guarantees
(content hash dedupe, event_id replay check, out-of-order rejection, transactional writes)
should be implemented once and hold regardless of how data arrives. The mechanism only
decides the `source` label and which optional metadata (event_id, occurred_at) is available.

## Configuration

Everything is environment-driven (see `.env.example`). There is no config file to deploy;
the same images run in compose or locally with different env values.