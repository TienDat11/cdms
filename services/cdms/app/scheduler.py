import logging
from datetime import datetime, timezone

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger

from . import vietful_client
from .config import settings
from .db import SessionLocal
from .ingestion import ingest
from .models import SyncRun

log = logging.getLogger(__name__)

_scheduler: BackgroundScheduler | None = None

EVENT_TYPE_BY_WEBHOOK_EVENT = {
    "product.created": "created",
    "product.updated": "updated",
    "product.activated": "activated",
    "product.deactivated": "deactivated",
}


def run_sync_cycle() -> int:
    """One full sweep of the Vietful product list.

    Every item goes through the same ingestion path as webhooks and excel
    uploads, so a sweep that finds nothing new is cheap and a sweep after a
    downtime automatically catches up on everything that changed.

    The Vietful list API has no 'changed since' filter, so each sweep walks
    all pages; dedupe on the ingestion side decides what is actually new.
    """
    db = SessionLocal()
    run = SyncRun(status="running")
    db.add(run)
    db.commit()
    run_id = run.id
    db.close()

    # Counters live in plain ints, not on the ORM row: ingest() may roll its
    # session back on a constraint conflict, and the SyncRun row must survive
    # that untouched. Each item gets its own session for the same reason.
    pages_fetched = events_seen = events_stored = 0
    status, error = "ok", None

    client = vietful_client.make_client()
    try:
        page_index = 0
        while True:
            data = vietful_client.fetch_products_page(client, page_index, settings.poll_page_size)
            pages_fetched += 1
            for item in data.get("items") or []:
                ingest_db = SessionLocal()
                try:
                    result = ingest(
                        ingest_db,
                        source="poll",
                        data=item,
                        # the list API exposes no per-item timestamp, so there is
                        # nothing to feed the out-of-order check here
                        occurred_at=None,
                    )
                finally:
                    ingest_db.close()
                events_seen += 1
                if result.status == "stored":
                    events_stored += 1
            total_pages = data.get("totalPages") or 0
            page_index += 1
            if page_index >= total_pages:
                break
    except vietful_client.VietfulUnavailable as exc:
        status, error = "failed", str(exc)
        log.warning("sync cycle failed: %s", exc)
    except Exception as exc:  # keep the scheduler alive no matter what
        status, error = "failed", f"{type(exc).__name__}: {exc}"
        log.exception("sync cycle crashed")
    finally:
        client.close()

    try:
        db = SessionLocal()
        run = db.get(SyncRun, run_id)
        if run is not None:
            run.status = status
            run.error = error
            run.pages_fetched = pages_fetched
            run.events_seen = events_seen
            run.events_stored = events_stored
            run.finished_at = datetime.now(timezone.utc)
            db.commit()
        db.close()
    except Exception:
        # the database itself may be the reason the cycle failed; never let
        # recording the outcome take the scheduler down
        log.exception("could not record sync run outcome")

    return run_id


def start_scheduler() -> BackgroundScheduler | None:
    global _scheduler
    if not settings.scheduler_enabled:
        return None
    if _scheduler is not None:
        return _scheduler

    _scheduler = BackgroundScheduler(daemon=True)
    _scheduler.add_job(
        run_sync_cycle,
        trigger=IntervalTrigger(seconds=settings.poll_interval_seconds),
        id="vietful-sweep",
        max_instances=1,  # a slow sweep must not overlap with the next tick
        coalesce=True,
    )
    _scheduler.start()
    log.info("scheduler started, sweep every %ss", settings.poll_interval_seconds)
    return _scheduler


def shutdown_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None


def scheduler_running() -> bool:
    return _scheduler is not None and _scheduler.running