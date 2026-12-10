# API reference

Both services expose interactive OpenAPI docs at `/docs` (CDMS: `http://localhost:8000/docs`,
Vietful emulator: `http://localhost:8001/docs`).

## CDMS (port 8000)

### Ingestion

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/webhooks/vietful` | webhook callback from Vietful. Body: `{event, eventId, occurredAt, data}` where event is `product.created/updated/activated/deactivated`. Returns 200 with a status (`stored`/`unchanged`/`duplicate`/`stale`), or 500 if CDMS itself failed (Vietful then redelivers). |
| POST | `/api/uploads/excel` | multipart upload of an .xlsx file with product rows. Returns per-row counters: `rows_total`, `rows_stored`, `rows_unchanged`, `rows_duplicate_in_file`, `rows_invalid`, plus up to 50 `errors`. |
| POST | `/api/sync/run` | manually trigger one poll sweep (used for demos and verification runs). Returns the SyncRun row. |

Excel column names: `sku`, `partnerSKU`, `productName`, `assetType`, `color`, `size`,
`description`, `isActive` (case-insensitive, any order; `tools/make_excel.py` generates a
valid sample). At least one of `sku`/`partnerSKU` is required per row. Files with more than
`CDMS_EXCEL_MAX_ROWS` data rows are rejected with 400.

### Query

| Method | Path | Notes |
|---|---|---|
| GET | `/api/products` | paged list. Params: `page`, `page_size` (max 5000), `keyword` (ilike over sku/partner_sku/product_name), `source`. |
| GET | `/api/products/{partner_sku}` | single product, 404 if unknown. |
| GET | `/api/products/{partner_sku}/changes` | change history for one product. |
| GET | `/api/ingestions` | audit log, newest first. Params: `source`, `status`, `limit` (max 10000). |
| GET | `/api/sync/runs` | recent poll cycles with counters and status. |
| GET | `/api/health` | database / vietful / scheduler status plus stored product count. |

## Vietful emulator (port 8001)

Implements the subset of the real Vietful API that CDMS consumes, shaped after its published
OpenAPI document:

| Method | Path | Notes |
|---|---|---|
| GET | `/api/v1/Products` | paged list (`Keyword`, `PartnerSKUs`, `SKUs`, `PageIndex`, `PageSize`), ExtPagedList response shape. |
| GET | `/api/v1/Products/{partnerSKU}` | single product. |
| POST | `/api/v1/Products` | bulk create; fires `product.created` webhooks. |
| PUT | `/api/v1/Products/{product_id}` | update; fires `product.updated`. |
| PUT | `/api/v1/Products/{product_id}/activate` / `de-activate` | fire `product.activated` / `product.deactivated`. |
| POST | `/api/v1/WebhookSubscribers` | register a callback endpoint; 204. Idempotent per endpoint. |

Webhook payloads: `{event, eventId, occurredAt, data}`; eventId is a fresh uuid per delivery.
The notifier retries a failing delivery (`VIETFUL_WEBHOOK_RETRIES`, default 3, with backoff)
and then gives up - CDMS's scheduled sweep is the safety net for lost deliveries.

Test-only endpoints (not part of the real API):

- `POST /api/v1/test/generate?count=&seed=` - adds faker products and fires webhooks.
- `POST /api/v1/test/failures` with `{mode: "500"|"timeout", seconds}` - opens a failure
  window on `/api/v1/Products`; `GET /api/v1/test/failures` shows what is left. Send
  `{"mode": "500", "seconds": 0}` to reset.

## Environment variables

### CDMS (`services/cdms/app/config.py`)

| Variable | Default | Meaning |
|---|---|---|
| `CDMS_DATABASE_URL` | `sqlite:///./cdms.db` | SQLAlchemy URL; postgres in real deployments. |
| `VIETFUL_BASE_URL` | `http://127.0.0.1:8001` | base URL of the inventory service. |
| `CDMS_POLL_INTERVAL_SECONDS` | `300` | scheduler interval. |
| `CDMS_POLL_PAGE_SIZE` | `100` | page size for the sweep. |
| `CDMS_HTTP_TIMEOUT_SECONDS` | `10` | per-request timeout toward Vietful. |
| `CDMS_HTTP_RETRIES` | `3` | retries on 5xx / transport errors, exponential backoff. |
| `CDMS_HTTP_BACKOFF_SECONDS` | `1.0` | backoff base. |
| `CDMS_EXCEL_MAX_ROWS` | `5000` | upload guard. |
| `CDMS_PUBLIC_BASE_URL` | `http://127.0.0.1:8000` | where Vietful can reach CDMS; used to register the webhook. |
| `CDMS_WEBHOOK_REGISTER_ATTEMPTS` | `5` | startup retries for webhook registration when Vietful is not up yet. |
| `CDMS_WEBHOOK_REGISTER_RETRY_SECONDS` | `10` | wait between registration attempts. |
| `CDMS_HEALTH_TIMEOUT_SECONDS` | `2.0` | timeout for the reachability probe behind /api/health. |
| `CDMS_SCHEDULER_ENABLED` | `1` | set `0` to disable scheduler/bootstrap (local runs). |

### Vietful (`services/vietful/app/config.py`)

| Variable | Default | Meaning |
|---|---|---|
| `VIETFUL_DATABASE_URL` | `sqlite:///./vietful.db` | emulator's own database. |
| `VIETFUL_PORT` | `8001` | listen port. |
| `VIETFUL_SEED_COUNT` | `200` | faker products seeded at first start. |
| `VIETFUL_WEBHOOK_RETRIES` | `3` | delivery attempts per event. |
| `VIETFUL_WEBHOOK_RETRY_BACKOFF_SECONDS` | `1.0` | backoff between attempts. |
| `VIETFUL_WEBHOOK_TIMEOUT_SECONDS` | `5.0` | per-delivery HTTP timeout. |