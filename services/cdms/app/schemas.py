from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class WebhookPayload(BaseModel):
    """Shape Vietful (the emulator) sends to webhook subscribers."""

    event: str
    eventId: str
    occurredAt: datetime | None = None
    data: dict[str, Any]


class ProductOut(BaseModel):
    id: int
    product_id: int | None
    sku: str | None
    partner_sku: str
    product_name: str | None
    asset_type: str | None
    has_serial: bool
    has_expiration: bool
    color: str | None
    size: str | None
    description: str | None
    is_active: bool
    units: list | None
    categories: list | None
    source: str
    content_hash: str
    version: int
    source_updated_at: datetime | None
    first_seen_at: datetime | None
    last_changed_at: datetime | None

    model_config = ConfigDict(from_attributes=True)


class PagedProducts(BaseModel):
    page: int
    page_size: int
    total: int
    items: list[ProductOut]


class IngestionEventOut(BaseModel):
    id: int
    event_id: str | None
    source: str
    partner_sku: str | None
    content_hash: str | None
    status: str
    detail: str | None
    occurred_at: datetime | None
    received_at: datetime | None

    model_config = ConfigDict(from_attributes=True)


class UploadResult(BaseModel):
    filename: str | None = None
    rows_total: int
    rows_stored: int
    rows_unchanged: int
    rows_duplicate_in_file: int
    rows_invalid: int
    errors: list[str] = Field(default_factory=list)


class WebhookResult(BaseModel):
    status: str  # stored | unchanged | duplicate | stale | error
    partner_sku: str | None = None
    detail: str | None = None


class SyncRunOut(BaseModel):
    id: int
    started_at: datetime | None
    finished_at: datetime | None
    status: str
    pages_fetched: int
    events_seen: int
    events_stored: int
    error: str | None

    model_config = ConfigDict(from_attributes=True)


class HealthOut(BaseModel):
    status: str
    database: str
    vietful: str
    scheduler_running: bool
    products_stored: int