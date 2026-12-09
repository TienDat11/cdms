import logging
import threading
import time
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, File, HTTPException, Query, UploadFile
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from . import scheduler, vietful_client
from .config import settings
from .db import get_db, init_db
from .excel_io import ExcelError, parse_products
from .ingestion import compute_content_hash, ingest, normalize
from .models import IngestionEvent, Product, ProductChange, SyncRun
from .schemas import (
    HealthOut,
    IngestionEventOut,
    PagedProducts,
    ProductOut,
    SyncRunOut,
    UploadResult,
    WebhookPayload,
    WebhookResult,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
log = logging.getLogger(__name__)

# Path Vietful pushes product events to; registered with Vietful at startup.
VIETFUL_WEBHOOK_PATH = "/api/webhooks/vietful"


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    scheduler.start_scheduler()
    # Register our webhook with Vietful and kick off one initial sweep in the
    # background so a fresh deployment has data without waiting a whole
    # interval. Both are best effort; the service still works without them.
    def bootstrap():
        client = vietful_client.make_client()
        endpoint = settings.public_base_url.rstrip("/") + VIETFUL_WEBHOOK_PATH
        try:
            # Vietful may not be up yet when we start; keep trying for a
            # bounded window before giving up (the scheduled sweep is the
            # fallback, so registration failure is not fatal).
            for _ in range(settings.webhook_register_attempts):
                if vietful_client.register_webhook(client, endpoint):
                    break
                time.sleep(settings.webhook_register_retry_seconds)
        finally:
            client.close()
        scheduler.run_sync_cycle()

    if settings.scheduler_enabled:
        threading.Thread(target=bootstrap, daemon=True).start()
    yield
    scheduler.shutdown_scheduler()


app = FastAPI(title="CDMS - Change Data Management Service", version="0.1.0", lifespan=lifespan)


@app.get("/api/health", response_model=HealthOut)
def health(db: Session = Depends(get_db)):
    database = "ok"
    try:
        db.execute(select(func.count()).select_from(Product))
    except Exception:
        database = "unavailable"

    vietful = vietful_client.probe()

    products_stored = 0
    if database == "ok":
        try:
            products_stored = db.query(func.count(Product.id)).scalar() or 0
        except Exception:
            products_stored = 0
    return HealthOut(
        status="ok" if database == "ok" else "degraded",
        database=database,
        vietful=vietful,
        scheduler_running=scheduler.scheduler_running(),
        products_stored=products_stored,
    )


@app.post(VIETFUL_WEBHOOK_PATH, response_model=WebhookResult)
def webhook_receiver(payload: WebhookPayload, db: Session = Depends(get_db)):
    """Callback endpoint Vietful pushes product events to.

    Always answers fast. 200 means 'processed or safely ignored' so Vietful
    stops retrying; a 500 (raised below on unexpected errors) tells Vietful
    to redeliver, which is safe because ingestion is idempotent.
    """
    event_type = scheduler.EVENT_TYPE_BY_WEBHOOK_EVENT.get(payload.event)
    try:
        result = ingest(
            db,
            source="webhook",
            data=payload.data,
            event_id=payload.eventId,
            occurred_at=payload.occurredAt,
            event_type=event_type,
        )
    except Exception as exc:
        # DB down or any unexpected failure: let Vietful retry later.
        log.exception("webhook ingestion failed for event %s", payload.eventId)
        raise HTTPException(status_code=500, detail=f"ingestion failed: {exc}")
    return WebhookResult(status=result.status, partner_sku=result.partner_sku, detail=result.detail)


@app.post("/api/uploads/excel", response_model=UploadResult)
async def excel_upload(file: UploadFile = File(...), db: Session = Depends(get_db)):
    content = await file.read()
    try:
        rows, parse_errors = parse_products(content, settings.excel_max_rows)
    except ExcelError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    stored = unchanged = dup_in_file = invalid = 0
    errors = list(parse_errors)
    seen_in_file: dict[str, str] = {}  # partner_sku -> hash of first row, for in-file duplicate reporting

    for row in rows:
        normalized = normalize(row)
        partner_sku = normalized.get("partner_sku")
        content_hash = compute_content_hash(normalized)
        if partner_sku in seen_in_file:
            if seen_in_file[partner_sku] == content_hash:
                dup_in_file += 1
                continue
        seen_in_file[partner_sku] = content_hash

        result = ingest(db, source="excel", data=row)
        if result.status == "stored":
            stored += 1
        elif result.status == "unchanged":
            unchanged += 1
        elif result.status == "invalid":
            invalid += 1
            errors.append(result.detail or "invalid row")

    return UploadResult(
        filename=file.filename,
        rows_total=len(rows),
        rows_stored=stored,
        rows_unchanged=unchanged,
        rows_duplicate_in_file=dup_in_file,
        rows_invalid=invalid,
        errors=errors[:50],
    )


@app.get("/api/products", response_model=PagedProducts)
def list_products(
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=5000),
    keyword: str | None = None,
    source: str | None = None,
    db: Session = Depends(get_db),
):
    query = select(Product)
    if keyword:
        pattern = f"%{keyword}%"
        query = query.where(
            or_(
                Product.sku.ilike(pattern),
                Product.partner_sku.ilike(pattern),
                Product.product_name.ilike(pattern),
            )
        )
    if source:
        query = query.where(Product.source == source)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    items = db.scalars(query.order_by(Product.id).offset((page - 1) * page_size).limit(page_size)).all()
    return PagedProducts(page=page, page_size=page_size, total=total, items=[ProductOut.model_validate(p) for p in items])


@app.get("/api/products/{partner_sku}", response_model=ProductOut)
def get_product(partner_sku: str, db: Session = Depends(get_db)):
    product = db.query(Product).filter(Product.partner_sku == partner_sku).first()
    if product is None:
        raise HTTPException(status_code=404, detail="product not found")
    return ProductOut.model_validate(product)


@app.get("/api/products/{partner_sku}/changes", response_model=list[IngestionEventOut])
def get_product_changes(partner_sku: str, db: Session = Depends(get_db)):
    # History view: reuse the change table but expose it through the event schema shape.
    changes = (
        db.query(ProductChange)
        .filter(ProductChange.partner_sku == partner_sku)
        .order_by(ProductChange.id)
        .all()
    )
    return [
        IngestionEventOut(
            id=c.id,
            event_id=None,
            source=c.source,
            partner_sku=c.partner_sku,
            content_hash=c.content_hash,
            status=c.change_type,
            detail=None,
            occurred_at=c.occurred_at,
            received_at=c.recorded_at,
        )
        for c in changes
    ]


@app.get("/api/ingestions", response_model=list[IngestionEventOut])
def list_ingestions(
    source: str | None = None,
    status: str | None = None,
    limit: int = Query(100, ge=1, le=10000),
    db: Session = Depends(get_db),
):
    query = select(IngestionEvent).order_by(IngestionEvent.id.desc()).limit(limit)
    if source:
        query = query.where(IngestionEvent.source == source)
    if status:
        query = query.where(IngestionEvent.status == status)
    events = db.scalars(query).all()
    return [IngestionEventOut.model_validate(e) for e in events]


@app.post("/api/sync/run", response_model=SyncRunOut)
def trigger_sync(db: Session = Depends(get_db)):
    """Manual trigger of one sweep, mainly for demos and verification runs."""
    run_id = scheduler.run_sync_cycle()
    run = db.query(SyncRun).filter(SyncRun.id == run_id).first()
    if run is None:
        raise HTTPException(status_code=500, detail="sync run row missing")
    return SyncRunOut.model_validate(run)


@app.get("/api/sync/runs", response_model=list[SyncRunOut])
def list_sync_runs(limit: int = Query(10, ge=1, le=100), db: Session = Depends(get_db)):
    runs = db.scalars(select(SyncRun).order_by(SyncRun.id.desc()).limit(limit)).all()
    return [SyncRunOut.model_validate(r) for r in runs]