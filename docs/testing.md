# Verification

Everything below was run by hand against a local stack (postgres 16 + both services).
The recorded results of one full pass are in [testing-results.md](testing-results.md).

## Smoke check

```
curl http://localhost:8000/api/health
curl "http://localhost:8000/api/products?page_size=5"
curl http://localhost:8000/api/sync/runs
```

## Polling

`POST /api/sync/run` triggers one sweep. The first run after an empty database stores the
whole seeded catalog; runs after that report `events_stored = 0` because unchanged content
is recognised by content hash.

## Webhook

CDMS registers itself as a webhook subscriber at startup. Generating products on the
emulator pushes one event per product:

```
curl -X POST "http://127.0.0.1:8001/api/v1/test/generate?count=5&seed=42"
curl "http://127.0.0.1:8000/api/ingestions?source=webhook"
```

Replaying the same payload (same `eventId`) answers `duplicate`; sending an `occurredAt`
older than the stored one answers `stale`.

## Excel upload

```
python tools/make_excel.py --rows 50 --dup-rows 5 --seed 42
curl -F "file=@tools/sample_upload.xlsx" http://127.0.0.1:8000/api/uploads/excel
```

Uploading the same file twice stores nothing the second time (`rows_unchanged`), and
invalid rows are reported individually without failing the whole file.

## Concurrency check

A throwaway async script ran the three mechanisms at once against the same stack: 200
webhook events at concurrency 20 with ~10% of them replaying an earlier `eventId`, a
100-row xlsx upload containing 10 exact duplicate rows, and 3 concurrent sync runs. Five
partner_skus were written by both the webhook burst and the Excel file, so the mechanisms
contended on the same keys. The final check was a group-by over the stored products:

```
SELECT partner_sku, COUNT(*) FROM products GROUP BY partner_sku HAVING COUNT(*) > 1;
```

which returned no rows.

## Fault injection

The Vietful emulator has a failure window (`POST /api/v1/test/failures`) that makes
`/api/v1/Products` return 500 or hang. Manual procedure used to validate resilience:

```
# open a 30s failure window
curl -X POST http://127.0.0.1:8001/api/v1/test/failures -H "Content-Type: application/json" -d "{\"mode\": \"500\", \"seconds\": 30}"

# trigger a sweep while failures are active -> expect status "failed" in /api/sync/runs
curl -X POST http://127.0.0.1:8000/api/sync/run

# reset
curl -X POST http://127.0.0.1:8001/api/v1/test/failures -H "Content-Type: application/json" -d "{\"mode\": \"500\", \"seconds\": 0}"

# sweep again -> expect status "ok", zero events_stored (idempotency), no duplicates
curl -X POST http://127.0.0.1:8000/api/sync/run
```

The recorded results of one full run of all of the above are in [testing-results.md](testing-results.md).