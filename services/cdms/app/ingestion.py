import hashlib
import json
import logging
from dataclasses import dataclass
from datetime import timezone

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .models import IngestionEvent, Product, ProductChange

log = logging.getLogger(__name__)

# Fields that define the business content of a product. Anything not listed
# here (timestamps, provenance) must not affect the hash, otherwise every
# poll would look like a change.
HASHED_FIELDS = (
    "sku",
    "partner_sku",
    "product_name",
    "asset_type",
    "has_serial",
    "has_expiration",
    "color",
    "size",
    "description",
    "is_active",
    "units",
    "categories",
)

# Change types a webhook event can map to (see scheduler.EVENT_TYPE_BY_WEBHOOK_EVENT).
KNOWN_EVENT_TYPES = ("created", "updated", "activated", "deactivated")


def normalize(data: dict) -> dict:
    """Map a raw Vietful/excel product dict onto our column names.

    Accepts both camelCase (Vietful JSON) and snake_case (excel rows) keys.
    """
    def pick(*names, default=None):
        for name in names:
            if name in data and data[name] is not None:
                return data[name]
        return default

    units = pick("units")
    if units is None and data.get("unitCode"):
        # excel rows carry a single unitCode instead of a units list
        units = [data["unitCode"]]

    normalized = {
        "product_id": pick("productId", "product_id"),
        "sku": pick("sku"),
        "partner_sku": pick("partnerSKU", "partner_sku", "partnerSku"),
        "product_name": pick("productName", "product_name"),
        "asset_type": pick("assetType", "asset_type"),
        "has_serial": bool(pick("hasSerial", "has_serial", default=False)),
        "has_expiration": bool(pick("hasExpiration", "has_expiration", default=False)),
        "color": pick("color"),
        "size": pick("size"),
        "description": pick("description"),
        "is_active": bool(pick("isActive", "is_active", default=True)),
        "units": units,
        "categories": pick("categories"),
    }
    # Vietful fills partnerSKU with sku when empty; mirror that rule so the
    # same product is not stored twice under two different keys.
    if not normalized["partner_sku"]:
        normalized["partner_sku"] = normalized["sku"]
    # excel cells can arrive as numbers; keep the hashed fields as strings so
    # the same product does not hash differently depending on the source
    for field in ("sku", "partner_sku", "product_name", "asset_type", "color", "size", "description"):
        value = normalized[field]
        if value is not None:
            normalized[field] = str(value)
    return normalized


def compute_content_hash(normalized: dict) -> str:
    payload = {field: normalized.get(field) for field in HASHED_FIELDS}
    blob = json.dumps(payload, sort_keys=True, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


@dataclass
class IngestionResult:
    status: str  # stored | unchanged | duplicate | stale | invalid
    partner_sku: str | None = None
    detail: str | None = None


def _as_utc(value):
    # sqlite hands back naive datetimes; treat those as UTC so comparisons
    # with tz-aware webhook timestamps do not blow up.
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _apply_to_product(product: Product, normalized: dict, change_type: str, source: str,
                      content_hash: str, occurred_at, db: Session) -> IngestionResult:
    if product.content_hash == content_hash:
        return IngestionResult("unchanged", product.partner_sku)

    # Out-of-order protection: a webhook carrying an older timestamp than
    # the state we already hold must not roll the product back.
    occurred_at = _as_utc(occurred_at)
    stored_at = _as_utc(product.source_updated_at)
    if occurred_at is not None and stored_at is not None:
        if occurred_at < stored_at:
            return IngestionResult("stale", product.partner_sku,
                                   f"event {occurred_at} older than stored {product.source_updated_at}")

    # A -> B -> A: the product row must move to the reverted state, but the
    # (partner_sku, content_hash) unique key on product_changes already has
    # this content recorded, so no new change row may be inserted.
    revert = db.query(ProductChange).filter(
        ProductChange.partner_sku == product.partner_sku,
        ProductChange.content_hash == content_hash,
    ).first() is not None

    for field in HASHED_FIELDS:
        setattr(product, field, normalized.get(field))
    if normalized.get("product_id") is not None:
        product.product_id = normalized["product_id"]
    product.source = source
    product.content_hash = content_hash
    product.version += 1
    if occurred_at is not None:
        product.source_updated_at = occurred_at

    if revert:
        return IngestionResult("stored", product.partner_sku,
                               f"version {product.version}, revert to previously recorded state")

    db.add(ProductChange(
        partner_sku=product.partner_sku,
        change_type=change_type,
        source=source,
        content_hash=content_hash,
        payload=normalized,
        occurred_at=occurred_at,
    ))
    return IngestionResult("stored", product.partner_sku, f"version {product.version}")


def ingest(db: Session, source: str, data: dict, event_id: str | None = None,
           occurred_at=None, event_type: str | None = None) -> IngestionResult:
    """Single ingestion path shared by poller, webhook receiver and excel upload.

    Exactly-once guarantees:
    - webhook replays are caught by the unique event_id on ingestion_events;
    - identical content is caught by the content hash against the stored row;
    - concurrent writers race on the unique partner_sku / (partner_sku, hash)
      constraints and the loser retries against the committed row.
    """
    normalized = normalize(data)
    partner_sku = normalized.get("partner_sku")

    if not partner_sku:
        result = IngestionResult("invalid", None, "no sku / partnerSKU in payload")
        _record_event(db, event_id, source, None, None, "invalid", result.detail, occurred_at)
        db.commit()
        return result

    # Replay check first: cheapest possible rejection for redelivered webhooks.
    if event_id is not None:
        existing = db.query(IngestionEvent).filter(IngestionEvent.event_id == event_id).first()
        if existing:
            result = IngestionResult("duplicate", partner_sku, f"event_id {event_id} already processed")
            return result

    content_hash = compute_content_hash(normalized)
    product = db.query(Product).filter(Product.partner_sku == partner_sku).with_for_update().first()

    try:
        if product is None:
            fields = {field: normalized.get(field) for field in HASHED_FIELDS if field != "partner_sku"}
            product = Product(
                partner_sku=partner_sku,
                source=source,
                content_hash=content_hash,
                version=1,
                source_updated_at=occurred_at,
                **fields,
            )
            if normalized.get("product_id") is not None:
                product.product_id = normalized["product_id"]
            db.add(product)
            change_type = event_type if event_type in KNOWN_EVENT_TYPES else "created"
            db.add(ProductChange(
                partner_sku=partner_sku,
                change_type=change_type,
                source=source,
                content_hash=content_hash,
                payload=normalized,
                occurred_at=occurred_at,
            ))
            result = IngestionResult("stored", partner_sku, "new product")
        else:
            change_type = event_type if event_type in KNOWN_EVENT_TYPES else "updated"
            result = _apply_to_product(product, normalized, change_type, source, content_hash, occurred_at, db)
        db.flush()
    except IntegrityError:
        # Another worker committed the same product between our SELECT and
        # INSERT/UPDATE. Roll back and retry once against the committed row.
        db.rollback()
        return _retry_after_conflict(db, source, data, event_id, occurred_at, event_type)

    _record_event(db, event_id, source, partner_sku, content_hash, result.status, result.detail, occurred_at)
    try:
        db.commit()
    except IntegrityError:
        # Lost a race on the event_id unique constraint: the other worker
        # already recorded this exact delivery.
        db.rollback()
        return IngestionResult("duplicate", partner_sku, f"event_id {event_id} committed by another worker")
    return result


def _retry_after_conflict(db: Session, source: str, data: dict, event_id, occurred_at, event_type) -> IngestionResult:
    db.expire_all()
    normalized = normalize(data)
    partner_sku = normalized.get("partner_sku")
    content_hash = compute_content_hash(normalized)

    if event_id is not None:
        existing = db.query(IngestionEvent).filter(IngestionEvent.event_id == event_id).first()
        if existing:
            return IngestionResult("duplicate", partner_sku, f"event_id {event_id} committed by another worker")

    product = db.query(Product).filter(Product.partner_sku == partner_sku).with_for_update().first()
    if product is None:
        # The conflicting insert vanished (unlikely); fall through as invalid
        # rather than looping forever.
        result = IngestionResult("invalid", partner_sku, "conflict but no stored row found")
    else:
        change_type = event_type if event_type in KNOWN_EVENT_TYPES else "updated"
        result = _apply_to_product(product, normalized, change_type, source, content_hash, occurred_at, db)

    _record_event(db, event_id, source, partner_sku, content_hash, result.status, result.detail, occurred_at)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return IngestionResult("duplicate", partner_sku, f"event_id {event_id} committed by another worker")
    return result


def _record_event(db: Session, event_id, source: str, partner_sku, content_hash,
                  status: str, detail, occurred_at) -> None:
    db.add(IngestionEvent(
        event_id=event_id,
        source=source,
        partner_sku=partner_sku,
        content_hash=content_hash,
        status=status,
        detail=detail,
        occurred_at=occurred_at,
    ))