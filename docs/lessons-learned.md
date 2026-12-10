# Lessons learned

Real problems hit while building this, and what came out of them.

## "Exactly once" needs database constraints, not just checks

The first version checked "do I already have this content?" in Python before inserting. Under
a concurrency check (20 concurrent webhook posts) two workers could both pass that check and both
insert. The fix was not a better lock in application code but unique constraints in the
database (`products.partner_sku`, the composite key on `product_changes`) plus catching
`IntegrityError` and re-reading the committed state. Application-level checks stay as a fast
path; the database is the real arbiter.

## SQLite and timezone-aware datetimes do not mix

The out-of-order protection compares `occurredAt` from the webhook with the stored
`source_updated_at`. On postgres both are timezone-aware; on sqlite the stored value comes
back naive and the comparison raises `TypeError: can't compare offset-naive and offset-aware
datetimes` - which only showed up in the sqlite run, not in the postgres run. A small
normalisation helper (`_as_utc`) fixed it, but the lesson is to assume the test database
behaves differently and to normalise at the boundary.

## Replay detection is free if you let the unique index do it

Webhook redelivery detection ended up being "try to insert the audit row with its event_id;
if the unique index rejects it, it is a replay". No lookup query needed. A side effect: a
replay is detected *after* the business logic already ran, so the audit row for the second
attempt is the one that is missing - which is correct but surprised me when checking the
audit rows afterwards.

## A full sweep is the honest polling answer

The Vietful list API has no "changed since" filter. Instead of trying to fake incremental
sync (client-side caches of hashes, watermark tricks), the poller just sweeps everything and
lets content-hash comparison make unchanged items cheap. Simpler, and it is also the only
design that self-heals after downtime. The cost is a constant-size load that grows with the
catalog, which is acceptable at this scale and would be replaced by a change-feed API if one
existed.

## Debug-only endpoints earn their place

The failure-injection and data-generation endpoints on the emulator made the resilience
requirements easy to exercise in minutes instead of requiring real outages. They are marked
as test endpoints and kept out of the "real API" contract docs, but they are part of why the
concurrency check could run at all.

## Small things that cost time

- `python-multipart` is a hard requirement for FastAPI `File(...)` uploads but not obvious
  from the error message ("Form data requires python-multipart").
- Pydantic v2 removed class-based `Config`; `ConfigDict(from_attributes=True)` replaced it.
- Query param caps on read endpoints (`page_size`, `limit`) matter: the verification runs
  need to read the full table back in one call to check counts, and the default caps made
  that silently partial until raised.
- Sending `{"mode": null}` to reset the failure window failed pydantic validation; resetting
  with `{"mode": "500", "seconds": 0}` works because the window is time-based.