"""The single place that reads configuration (environment variables and backend/.env)."""
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    # backend/.env is found no matter which folder the server is started from; real environment variables win.
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", extra="ignore", env_ignore_empty=True)

    environment: str = "development"  # "production" turns on the stricter start-up checks

    # --- database ---
    database_url: str = ""
    db_pool_size: int = 10
    db_max_overflow: int = 10
    db_statement_timeout_ms: int = 15000  # a runaway query is cancelled by PostgreSQL after this long
    run_migrations_on_start: bool | None = None  # None = yes in development, no in production (run database.migrate as a release step)

    # --- web ---
    cors_origins: str = "http://localhost:5173,http://localhost:5174,http://localhost:4173"
    media_base_url: str = ""  # public origin that serves /media; empty = same origin as the API
    behind_proxy: bool = False  # true on Railway & similar hosts, so rate limits see the real client IP
    proxy_hops: int = 1  # how many proxies sit in front of the API (each one appends to X-Forwarded-For)
    client_ip_header: str = ""  # e.g. CF-Connecting-IP when Cloudflare is in front; wins over X-Forwarded-For
    max_body_mb: int = 5  # requests with a bigger Content-Length are refused before they are read

    # --- admin login ---
    jwt_secret: str = ""  # at least 32 characters, always required
    jwt_issuer: str = "rasoi-admin"
    jwt_audience: str = "rasoi-admin-panel"
    jwt_expire_minutes: int = 60 * 8
    bootstrap_username: str = "owner"  # first owner account, created once when the admins table is empty
    bootstrap_password: str = ""
    export_key: str = "mysecret123"

    # --- dish photos ---
    cloudinary_cloud_name: str = ""
    cloudinary_api_key: str = ""
    cloudinary_api_secret: str = ""
    cloudinary_folder: str = "rasoi/dishes"
    upload_dir: str = ""  # development fallback only (empty = backend/admin/uploads); production uses Cloudinary
    max_upload_mb: int = 3
    admin_dist_dir: str = ""  # built admin panel to serve at /admin (empty = ../admin/dist, skipped if missing)
    site_dist_dir: str = ""   # built customer site to serve at / (empty = ../user/dist, skipped if missing)

    # --- misc ---
    tz_offset_minutes: int = 330  # dashboard "today" (India = 330)
    redis_url: str = ""  # optional: share rate-limit counters across instances
    order_archive_days: int = 30  # delivered / cancelled orders older than this are archived automatically
    log_retention_days: int = 90  # processed outbox events and audit log rows older than this are deleted

    @property
    def migrate_on_start(self) -> bool:
        return (not self.is_production) if self.run_migrations_on_start is None else self.run_migrations_on_start

    @property
    def is_production(self) -> bool:
        return self.environment.strip().lower() == "production"

    @property
    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def cloudinary_enabled(self) -> bool:
        return bool(self.cloudinary_cloud_name and self.cloudinary_api_key and self.cloudinary_api_secret)

    @property
    def upload_path(self) -> Path:
        return Path(self.upload_dir) if self.upload_dir else BACKEND_DIR / "admin" / "uploads"


@lru_cache
def get_settings() -> Settings:
    return Settings()
