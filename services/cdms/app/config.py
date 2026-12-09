import os


class Settings:
    def __init__(self):
        # Database for the CDMS itself. Vietful has its own database.
        self.database_url = os.getenv(
            "CDMS_DATABASE_URL", "sqlite:///./cdms.db"
        )
        # Base URL of the (emulated) Vietful inventory service.
        self.vietful_base_url = os.getenv("VIETFUL_BASE_URL", "http://127.0.0.1:8001")
        # How often the scheduler pulls the full product list from Vietful.
        self.poll_interval_seconds = int(os.getenv("CDMS_POLL_INTERVAL_SECONDS", "300"))
        self.poll_page_size = int(os.getenv("CDMS_POLL_PAGE_SIZE", "100"))
        # HTTP behaviour when talking to Vietful.
        self.http_timeout_seconds = float(os.getenv("CDMS_HTTP_TIMEOUT_SECONDS", "10"))
        self.http_retries = int(os.getenv("CDMS_HTTP_RETRIES", "3"))
        self.http_backoff_seconds = float(os.getenv("CDMS_HTTP_BACKOFF_SECONDS", "1.0"))
        # Timeout for the cheap reachability probe behind /api/health. Kept
        # separate and short so health checks never block on a slow Vietful.
        self.health_timeout_seconds = float(os.getenv("CDMS_HEALTH_TIMEOUT_SECONDS", "2.0"))
        # Upload guard: reject excel files with more data rows than this.
        self.excel_max_rows = int(os.getenv("CDMS_EXCEL_MAX_ROWS", "5000"))
        # Public base URL of this service, used to register the webhook
        # callback with Vietful on startup. Only matters for the webhook path.
        self.public_base_url = os.getenv("CDMS_PUBLIC_BASE_URL", "http://127.0.0.1:8000")
        # Startup retry policy for webhook registration: Vietful may not be
        # up yet when CDMS boots, so keep trying for a bounded window.
        self.webhook_register_attempts = int(os.getenv("CDMS_WEBHOOK_REGISTER_ATTEMPTS", "5"))
        self.webhook_register_retry_seconds = float(
            os.getenv("CDMS_WEBHOOK_REGISTER_RETRY_SECONDS", "10")
        )
        # Set to 0/false to disable the scheduler (e.g. for local runs).
        self.scheduler_enabled = os.getenv("CDMS_SCHEDULER_ENABLED", "1") not in ("0", "false", "no")


settings = Settings()