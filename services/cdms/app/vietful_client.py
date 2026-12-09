import logging
import random
import time

import httpx

from .config import settings

log = logging.getLogger(__name__)


# Paths from the Vietful OpenAPI document.
PRODUCTS_PATH = "/api/v1/Products"
WEBHOOK_SUBSCRIBERS_PATH = "/api/v1/WebhookSubscribers"


class VietfulUnavailable(Exception):
    """Vietful could not be reached after all retries."""


def _request_with_retries(client: httpx.Client, method: str, url: str, **kwargs) -> httpx.Response:
    last_error = None
    for attempt in range(1, settings.http_retries + 1):
        try:
            response = client.request(method, url, **kwargs)
            if response.status_code >= 500:
                # Server-side failure: worth retrying, same as a transport error.
                last_error = VietfulUnavailable(f"HTTP {response.status_code} from {url}")
            else:
                response.raise_for_status()
                return response
        except httpx.HTTPError as exc:
            last_error = VietfulUnavailable(f"{type(exc).__name__}: {exc}")
        if attempt < settings.http_retries:
            # Exponential backoff with a bit of jitter so concurrent CDMS
            # workers do not retry in lockstep.
            delay = settings.http_backoff_seconds * (2 ** (attempt - 1))
            delay += random.uniform(0, delay * 0.25)
            time.sleep(delay)
    raise VietfulUnavailable(str(last_error))


def fetch_products_page(client: httpx.Client, page_index: int, page_size: int) -> dict:
    """One page of GET /api/v1/Products, returned as the raw ExtPagedList dict."""
    response = _request_with_retries(
        client,
        "GET",
        PRODUCTS_PATH,
        params={"PageIndex": page_index, "PageSize": page_size},
    )
    return response.json()


def iter_all_products(client: httpx.Client, page_size: int | None = None):
    """Yield every product from Vietful, page by page.

    The Vietful list API has no 'changed since' filter, so a full sweep is
    the only way to discover new or changed products by polling. Dedupe on
    the CDMS side keeps repeated sweeps cheap in storage terms.
    """
    page_size = page_size or settings.poll_page_size
    page_index = 0
    while True:
        data = fetch_products_page(client, page_index, page_size)
        items = data.get("items") or []
        for item in items:
            yield item
        total_pages = data.get("totalPages") or 0
        page_index += 1
        if page_index >= total_pages:
            break


def register_webhook(client: httpx.Client, callback_url: str) -> bool:
    """Tell Vietful to push product events to our webhook endpoint.

    Best effort: if Vietful is down at startup the scheduler sweep still
    picks up changes, so a failure here is logged, not raised.
    """
    try:
        response = _request_with_retries(
            client,
            "POST",
            WEBHOOK_SUBSCRIBERS_PATH,
            json={"endpoint": callback_url},
        )
        return response.status_code in (200, 201, 204)
    except VietfulUnavailable as exc:
        log.warning("could not register webhook %s: %s", callback_url, exc)
        return False


def probe() -> str:
    """One cheap reachability check for the health endpoint.

    Deliberately a single request with a short timeout and no retries: a
    health check should answer quickly, not wait out the retry budget.
    """
    try:
        response = httpx.get(
            settings.vietful_base_url.rstrip("/") + PRODUCTS_PATH,
            params={"PageIndex": 0, "PageSize": 1},
            timeout=settings.health_timeout_seconds,
        )
        return "ok" if response.status_code == 200 else f"http {response.status_code}"
    except httpx.HTTPError:
        return "unreachable"


def make_client() -> httpx.Client:
    return httpx.Client(base_url=settings.vietful_base_url, timeout=settings.http_timeout_seconds)