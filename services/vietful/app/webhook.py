import logging
import time
import uuid
from datetime import datetime, timezone
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import VietfulWebhookSubscriber

logger = logging.getLogger(__name__)


def notify_subscribers(db_session: Session, event: str, product_dto: dict[str, Any]) -> None:
    subscribers = db_session.scalars(select(VietfulWebhookSubscriber)).all()
    if not subscribers:
        return

    cfg = get_settings()
    max_attempts = max(1, cfg.webhook_retries)
    payload = {
        "event": event,
        "eventId": str(uuid.uuid4()),
        "occurredAt": datetime.now(timezone.utc).isoformat(),
        "data": product_dto,
    }

    with httpx.Client(timeout=cfg.webhook_timeout_seconds) as client:
        for sub in subscribers:
            for attempt in range(1, max_attempts + 1):
                try:
                    resp = client.post(sub.endpoint, json=payload)
                    resp.raise_for_status()
                    break
                except Exception as exc:
                    logger.warning(
                        "Webhook delivery failed (event=%s, endpoint=%s, attempt=%d/%d): %s",
                        event,
                        sub.endpoint,
                        attempt,
                        max_attempts,
                        exc,
                    )
                    if attempt < max_attempts and cfg.webhook_retry_backoff_seconds > 0:
                        time.sleep(cfg.webhook_retry_backoff_seconds * attempt)
