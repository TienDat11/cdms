# Change Data Management Service (CDMS)

A prototype of a Change Data Management Service built for the kSynerX preliminary job test.

CDMS stores **only new or changed data** about inventory products coming from the Vietful
inventory service. It accepts product data through three mechanisms:

1. **Scheduled polling** - a background scheduler pulls the full product list from Vietful
   at a fixed interval (default 5 minutes, configurable).
2. **Webhook callbacks** - Vietful pushes product events (created / updated / activated /
   deactivated) to a REST endpoint on CDMS.
3. **Excel uploads** - product rows can be uploaded through a REST endpoint as .xlsx files.

All three mechanisms funnel into a single ingestion pipeline that guarantees *exactly-once*
storage: the same product content is never stored twice, replays are ignored, and out-of-order
updates cannot roll a product back to an older state.

The repository also contains **Vietful Inventory Service emulator** - a small FastAPI service
that mimics the Products API of the real Vietful service (based on its published OpenAPI doc),
seeds itself with faker-generated product data, pushes webhooks to subscribers, and has a
failure-injection endpoint so resilience can be tested.

## Repository layout

```
docker-compose.yml        one-command deployment (postgres + vietful + cdms)
.env.example              copy to .env and adjust if needed
db/
  init/                   SQL run once when the postgres container starts
  schema.sql              reference DDL of the CDMS tables
services/
  vietful/                Vietful inventory service emulator (FastAPI, port 8001)
  cdms/                   the Change Data Management Service itself (FastAPI, port 8000)
tools/
  make_excel.py           generates sample upload spreadsheets
docs/
  architecture.md         components and data flow
  database.md             tables, keys, and why they look like this
  api.md                  endpoint reference for both services
  exactly-once.md         the dedupe strategy in detail
  failure-handling.md     what happens when each piece fails
  testing.md              manual verification procedure
  testing-results.md      recorded results of the last full run
  lessons-learned.md      problems hit during development and how they were solved
  open-source.md          third-party libraries and code used
```

## Quick start (Docker)

Everything runs on a single machine with:

```
docker compose up --build
```

That starts:

- postgres on `localhost:5432` (two databases: `cdms` and `vietful`)
- the Vietful emulator on `localhost:8001` (seeded with 200 faker products)
- CDMS on `localhost:8000`

On startup CDMS registers its webhook with Vietful and runs one initial sweep, so data shows
up without waiting for the first scheduled interval.

Check it works:

```
curl http://localhost:8000/api/health
curl "http://localhost:8000/api/products?page_size=5"
curl http://localhost:8000/api/sync/runs
```

Interactive API docs are at `http://localhost:8000/docs` (CDMS) and
`http://localhost:8001/docs` (Vietful emulator).

## Running without Docker (local development)

Each service is a plain FastAPI app and can run against any PostgreSQL (or sqlite for a quick
try). From `services/vietful` and `services/cdms`:

```
pip install -r requirements.txt
uvicorn app.main:app --port 8001     # vietful, with VIETFUL_DATABASE_URL set
uvicorn app.main:app --port 8000     # cdms, with CDMS_DATABASE_URL and VIETFUL_BASE_URL set
```

Environment variables for both services are listed in `.env.example` and documented in
[docs/api.md](docs/api.md).

## Verification

[docs/testing.md](docs/testing.md) has the manual verification procedure (polling,
webhook, excel upload, concurrency, fault injection) and
[docs/testing-results.md](docs/testing-results.md) has the recorded results of a full run.

Quick pass over all three mechanisms after `docker compose up --build`:

```
curl http://localhost:8000/api/health
# polling: trigger one sweep (first run stores the seeded catalog)
curl -X POST http://localhost:8000/api/sync/run
# webhook: generate products on the emulator, CDMS receives them via callback
curl -X POST "http://localhost:8001/api/v1/test/generate?count=5&seed=42"
# excel: build a sample file and upload it
python tools/make_excel.py --rows 50 --dup-rows 5 --seed 42
curl -F "file=@tools/sample_upload.xlsx" http://localhost:8000/api/uploads/excel
```

## Implemented vs not finished

Implemented:

- All three ingestion mechanisms (scheduled polling, webhook callbacks, Excel upload)
  behind one exactly-once ingestion pipeline.
- Vietful emulator with faker-seeded data, webhook push with retries, and failure
  injection for resilience testing.
- PostgreSQL storage, docker-compose single-machine deployment, and a recorded manual
  verification pass (docs/testing-results.md).
- Failure handling for Vietful outages, duplicate deliveries, out-of-order events and
  service restarts (docs/failure-handling.md).

Not finished / deliberately out of scope:

- The compose stack has not been executed on a machine with docker at verification
  time; everything was verified running natively against PostgreSQL instead (see the
  caveat in docs/testing-results.md).
- No UI; everything is REST + JSON.
- No authentication on the REST endpoints (would matter in production, not for this
  prototype).
- The Vietful emulator implements only the subset of the real API that CDMS uses
  (Products endpoints plus webhook subscriber registration); orders, shipments and
  the rest are out of scope.
- No "changed since" filtering on the poller, because the Vietful list API does not
  offer one; the poller always sweeps the full list and relies on content-hash dedupe.
- Webhook delivery losses longer than Vietful's retry budget are only recovered by the
  next scheduled sweep, not in real time.