from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Index, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def utcnow():
    return datetime.now(timezone.utc)


class Product(Base):
    """Latest known state of one product. One row per partner_sku.

    partner_sku is the natural key Vietful uses for lookups, so it is the
    dedupe key for everything the service stores.
    """

    __tablename__ = "products"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sku: Mapped[str | None] = mapped_column(String(128), nullable=True)
    partner_sku: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    product_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    asset_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    has_serial: Mapped[bool] = mapped_column(Boolean, default=False)
    has_expiration: Mapped[bool] = mapped_column(Boolean, default=False)
    color: Mapped[str | None] = mapped_column(String(64), nullable=True)
    size: Mapped[str | None] = mapped_column(String(64), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    units: Mapped[list | None] = mapped_column(JSON, nullable=True)
    categories: Mapped[list | None] = mapped_column(JSON, nullable=True)

    # Provenance of the current row state.
    source: Mapped[str] = mapped_column(String(16), default="poll")  # poll | webhook | excel
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1)
    # updated_at reported by the source system, when we have it. Used to
    # reject out-of-order updates (a late webhook must not overwrite a
    # newer state seen through polling).
    source_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=utcnow
    )

    __table_args__ = (Index("ix_products_content_hash", "content_hash"),)


class ProductChange(Base):
    """Append-only change history. One row per accepted change.

    The unique constraint on (partner_sku, content_hash) is the last line
    of defence against duplicates: even if two ingestion paths race, the
    same content can only be recorded once.
    """

    __tablename__ = "product_changes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    partner_sku: Mapped[str] = mapped_column(String(128), nullable=False)
    change_type: Mapped[str] = mapped_column(String(32), nullable=False)  # created | updated | activated | deactivated
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    occurred_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        UniqueConstraint("partner_sku", "content_hash", name="uq_change_partner_sku_hash"),
        Index("ix_product_changes_partner_sku", "partner_sku"),
    )


class IngestionEvent(Base):
    """Audit log of every ingestion attempt, accepted or not.

    event_id is only present for webhook deliveries (Vietful sends one per
    notification). It is unique, so a replayed webhook is detected here.
    """

    __tablename__ = "ingestion_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_id: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    partner_sku: Mapped[str | None] = mapped_column(String(128), nullable=True)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    # stored | unchanged | duplicate | stale | invalid | error
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    occurred_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (Index("ix_ingestion_events_source_status", "source", "status"),)


class SyncRun(Base):
    """One scheduled poll cycle against Vietful, with its outcome."""

    __tablename__ = "sync_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="running")  # running | ok | failed
    pages_fetched: Mapped[int] = mapped_column(Integer, default=0)
    events_seen: Mapped[int] = mapped_column(Integer, default=0)
    events_stored: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)