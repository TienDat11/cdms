import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    database_url: str
    port: int
    seed_count: int
    webhook_retries: int
    webhook_retry_backoff_seconds: float
    webhook_timeout_seconds: float


def get_settings() -> Settings:
    return Settings(
        database_url=os.getenv("VIETFUL_DATABASE_URL", "sqlite:///./vietful.db"),
        port=int(os.getenv("VIETFUL_PORT", "8001")),
        seed_count=int(os.getenv("VIETFUL_SEED_COUNT", "200")),
        webhook_retries=int(os.getenv("VIETFUL_WEBHOOK_RETRIES", "3")),
        webhook_retry_backoff_seconds=float(
            os.getenv("VIETFUL_WEBHOOK_RETRY_BACKOFF_SECONDS", "1.0")
        ),
        webhook_timeout_seconds=float(os.getenv("VIETFUL_WEBHOOK_TIMEOUT_SECONDS", "5.0")),
    )


settings = get_settings()
