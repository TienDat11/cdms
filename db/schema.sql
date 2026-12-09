-- Reference DDL for the CDMS database.
-- The application creates these tables with SQLAlchemy (Base.metadata.create_all),
-- so this file is documentation of the schema rather than something that must be
-- applied by hand. Column types follow the SQLAlchemy models in services/cdms/app/models.py.

CREATE TABLE products (
    id                  SERIAL PRIMARY KEY,
    product_id          INTEGER,
    sku                 VARCHAR(128),
    partner_sku         VARCHAR(128) NOT NULL UNIQUE,
    product_name        VARCHAR(512),
    asset_type          VARCHAR(64),
    has_serial          BOOLEAN NOT NULL DEFAULT FALSE,
    has_expiration      BOOLEAN NOT NULL DEFAULT FALSE,
    color               VARCHAR(64),
    size                VARCHAR(64),
    description         TEXT,
    is_active           BOOLEAN NOT NULL DEFAULT TRUE,
    units               JSON,
    categories          JSON,
    -- provenance of the current row state
    source              VARCHAR(16) NOT NULL DEFAULT 'poll',   -- poll | webhook | excel
    content_hash        VARCHAR(64) NOT NULL,
    version             INTEGER NOT NULL DEFAULT 1,
    source_updated_at   TIMESTAMPTZ,                            -- from webhook occurredAt, when available
    first_seen_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_changed_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX ix_products_content_hash ON products (content_hash);

-- Append-only history: one row per accepted change.
CREATE TABLE product_changes (
    id           SERIAL PRIMARY KEY,
    partner_sku  VARCHAR(128) NOT NULL,
    change_type  VARCHAR(32) NOT NULL,           -- created | updated | activated | deactivated
    source       VARCHAR(16) NOT NULL,
    content_hash VARCHAR(64) NOT NULL,
    payload      JSON,
    occurred_at  TIMESTAMPTZ,
    recorded_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_change_partner_sku_hash UNIQUE (partner_sku, content_hash)
);

CREATE INDEX ix_product_changes_partner_sku ON product_changes (partner_sku);

-- Audit log of every ingestion attempt, accepted or not.
CREATE TABLE ingestion_events (
    id           SERIAL PRIMARY KEY,
    event_id     VARCHAR(64) UNIQUE,             -- set for webhook deliveries; replays collide here
    source       VARCHAR(16) NOT NULL,
    partner_sku  VARCHAR(128),
    content_hash VARCHAR(64),
    status       VARCHAR(32) NOT NULL,           -- stored | unchanged | duplicate | stale | invalid | error
    detail       TEXT,
    occurred_at  TIMESTAMPTZ,
    received_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX ix_ingestion_events_source_status ON ingestion_events (source, status);

-- One row per scheduled poll cycle.
CREATE TABLE sync_runs (
    id            SERIAL PRIMARY KEY,
    started_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at   TIMESTAMPTZ,
    status        VARCHAR(16) NOT NULL DEFAULT 'running',   -- running | ok | failed
    pages_fetched INTEGER NOT NULL DEFAULT 0,
    events_seen   INTEGER NOT NULL DEFAULT 0,
    events_stored INTEGER NOT NULL DEFAULT 0,
    error         TEXT
);