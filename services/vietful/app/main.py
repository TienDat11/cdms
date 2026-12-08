import asyncio
import time
from collections.abc import Generator
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import create_engine, func, or_, select
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings
from app.faker_data import generate_products
from app.models import Base, VietfulProduct, VietfulWebhookSubscriber
from app.schemas import (
    CategoryDto,
    CreateProductDto,
    FailureWindowRequest,
    ProductDto,
    UpdateProductDto,
    WebhookSubscriberDto,
    build_paged_list,
)
from app.webhook import notify_subscribers

_settings = get_settings()
_connect_args = {"check_same_thread": False} if _settings.database_url.startswith("sqlite") else {}
engine = create_engine(_settings.database_url, connect_args=_connect_args)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

# In-memory failure injection window for CDMS resilience tests.
_failure_window: dict[str, Any] = {"mode": None, "expires_at": 0.0}


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _to_product_dto(row: VietfulProduct) -> dict[str, Any]:
    raw_cats = row.categories or []
    cats = [
        CategoryDto(
            id=c.get("id") if isinstance(c, dict) else None,
            name=c.get("name") if isinstance(c, dict) else str(c),
        ).model_dump()
        for c in raw_cats
    ]
    return ProductDto(
        productId=row.product_id,
        sku=row.sku,
        partnerSKU=row.partner_sku,
        productName=row.product_name,
        assetType=row.asset_type,
        hasSerial=row.has_serial,
        hasExpiration=row.has_expiration,
        color=row.color,
        size=row.size,
        description=row.description,
        isActive=row.is_active,
        units=row.units,
        categories=cats,
    ).model_dump()


def _normalize_categories(raw: list[Any]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for item in raw:
        if isinstance(item, dict):
            result.append({"id": item.get("id"), "name": item.get("name")})
        else:
            result.append({"id": None, "name": str(item)})
    return result


@asynccontextmanager
async def lifespan(_: FastAPI):
    Base.metadata.create_all(bind=engine)
    cfg = get_settings()
    if cfg.seed_count > 0:
        with SessionLocal() as db:
            existing = db.scalar(select(func.count()).select_from(VietfulProduct)) or 0
            if existing == 0:
                rows = generate_products(cfg.seed_count)
                db.add_all([VietfulProduct(**r) for r in rows])
                db.commit()
    yield


app = FastAPI(title="Vietful Inventory Emulator", version="1.0.0", lifespan=lifespan)


@app.middleware("http")
async def failure_injection_middleware(request: Request, call_next):
    if request.url.path.startswith("/api/v1/Products"):
        mode = _failure_window.get("mode")
        expires_at = _failure_window.get("expires_at", 0.0)
        if mode and time.monotonic() < expires_at:
            if mode == "500":
                return JSONResponse(status_code=500, content={"detail": "Injected 500 failure"})
            if mode == "timeout":
                await asyncio.sleep(30)
    return await call_next(request)


@app.get("/api/v1/Products")
def list_products(
    Keyword: str | None = Query(default=None),
    PartnerSKUs: str | None = Query(default=None),
    SKUs: str | None = Query(default=None),
    PageIndex: int = Query(default=0, ge=0),
    PageSize: int = Query(default=10, ge=1),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(VietfulProduct)

    if Keyword:
        pattern = f"%{Keyword}%"
        stmt = stmt.where(
            or_(
                VietfulProduct.sku.ilike(pattern),
                VietfulProduct.partner_sku.ilike(pattern),
                VietfulProduct.product_name.ilike(pattern),
            )
        )

    if PartnerSKUs:
        partner_list = [s.strip() for s in PartnerSKUs.split(",") if s.strip()]
        if partner_list:
            stmt = stmt.where(VietfulProduct.partner_sku.in_(partner_list))

    if SKUs:
        sku_list = [s.strip() for s in SKUs.split(",") if s.strip()]
        if sku_list:
            stmt = stmt.where(VietfulProduct.sku.in_(sku_list))

    total_count = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(
        stmt.order_by(VietfulProduct.product_id.asc())
        .offset(PageIndex * PageSize)
        .limit(PageSize)
    ).all()

    items = [_to_product_dto(r) for r in rows]
    return build_paged_list(items, PageIndex, PageSize, total_count)


@app.post("/api/v1/Products")
def create_products(
    payload: list[CreateProductDto],
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    created_rows: list[VietfulProduct] = []
    for item in payload:
        row = VietfulProduct(
            sku=item.sku,
            partner_sku=item.partnerSKU or item.sku,
            product_name=item.productName,
            asset_type=item.assetType,
            has_serial=bool(item.serialType),
            has_expiration=item.isExpiryDate,
            color=item.color,
            size=item.size,
            description=item.description,
            is_active=True,
            units=[item.unitCode] if item.unitCode else [],
            categories=_normalize_categories(item.categories),
        )
        db.add(row)
        created_rows.append(row)

    db.commit()
    dtos: list[dict[str, Any]] = []
    for row in created_rows:
        db.refresh(row)
        dto = _to_product_dto(row)
        dtos.append(dto)
        notify_subscribers(db, "product.created", dto)
    return dtos


@app.get("/api/v1/Products/{partnerSKU}")
def get_product_by_partner_sku(
    partnerSKU: str,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = db.scalar(
        select(VietfulProduct).where(VietfulProduct.partner_sku == partnerSKU)
    )
    if not row:
        raise HTTPException(status_code=404, detail="Product not found")
    return _to_product_dto(row)


@app.put("/api/v1/Products/{product_id}")
def update_product(
    product_id: int,
    payload: UpdateProductDto,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = db.get(VietfulProduct, product_id)
    if not row:
        raise HTTPException(status_code=404, detail="Product not found")

    updates = payload.model_dump(exclude_unset=True)
    if "sku" in updates:
        row.sku = updates["sku"]
    if "partnerSKU" in updates:
        row.partner_sku = updates["partnerSKU"]
    if "productName" in updates:
        row.product_name = updates["productName"]
    if "assetType" in updates:
        row.asset_type = updates["assetType"]
    if "serialType" in updates:
        row.has_serial = bool(updates["serialType"])
    if "isExpiryDate" in updates and updates["isExpiryDate"] is not None:
        row.has_expiration = updates["isExpiryDate"]
    if "color" in updates:
        row.color = updates["color"]
    if "size" in updates:
        row.size = updates["size"]
    if "description" in updates:
        row.description = updates["description"]
    if "unitCode" in updates:
        row.units = [updates["unitCode"]] if updates["unitCode"] else []
    if "categories" in updates and updates["categories"] is not None:
        row.categories = _normalize_categories(updates["categories"])

    row.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(row)
    dto = _to_product_dto(row)
    notify_subscribers(db, "product.updated", dto)
    return dto


def _set_product_active(
    product_id: int,
    active: bool,
    event: str,
    db: Session,
) -> dict[str, Any]:
    row = db.get(VietfulProduct, product_id)
    if not row:
        raise HTTPException(status_code=404, detail="Product not found")
    row.is_active = active
    row.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(row)
    dto = _to_product_dto(row)
    notify_subscribers(db, event, dto)
    return dto


@app.put("/api/v1/Products/{product_id}/activate")
def activate_product(product_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    return _set_product_active(product_id, True, "product.activated", db)


@app.put("/api/v1/Products/{product_id}/de-activate")
def deactivate_product(product_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    return _set_product_active(product_id, False, "product.deactivated", db)


@app.post("/api/v1/WebhookSubscribers", status_code=204)
def register_webhook_subscriber(
    payload: WebhookSubscriberDto,
    db: Session = Depends(get_db),
) -> Response:
    existing = db.scalar(
        select(VietfulWebhookSubscriber).where(
            VietfulWebhookSubscriber.endpoint == payload.endpoint
        )
    )
    if not existing:
        db.add(VietfulWebhookSubscriber(endpoint=payload.endpoint))
        db.commit()
    return Response(status_code=204)


@app.post("/api/v1/test/generate")
def generate_test_products(
    count: int = Query(default=10, ge=1),
    seed: int | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, int]:
    rows = [VietfulProduct(**r) for r in generate_products(count, seed=seed)]
    db.add_all(rows)
    db.commit()
    for row in rows:
        db.refresh(row)
        notify_subscribers(db, "product.created", _to_product_dto(row))
    return {"created": count}


@app.post("/api/v1/test/failures")
def set_failure_window(payload: FailureWindowRequest) -> dict[str, Any]:
    _failure_window["mode"] = payload.mode
    _failure_window["expires_at"] = time.monotonic() + payload.seconds
    return get_failure_window()


@app.get("/api/v1/test/failures")
def get_failure_window() -> dict[str, Any]:
    remaining = max(0.0, _failure_window.get("expires_at", 0.0) - time.monotonic())
    active = bool(_failure_window.get("mode")) and remaining > 0
    return {
        "active": active,
        "mode": _failure_window.get("mode") if active else None,
        "remainingSeconds": round(remaining, 2),
    }
