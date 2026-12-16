from __future__ import annotations

import os
from dataclasses import dataclass, field

from dotenv import load_dotenv

load_dotenv()


def _db_url(raw: str) -> str:
    """Railway and Heroku give postgres:// or postgresql://; SQLAlchemy needs the psycopg driver name."""
    if raw.startswith("postgres://"):
        raw = "postgresql://" + raw[len("postgres://"):]
    if raw.startswith("postgresql://"):
        raw = "postgresql+psycopg://" + raw[len("postgresql://"):]
    return raw


@dataclass(frozen=True)
class Settings:
    database_url: str = field(default_factory=lambda: _db_url(os.getenv("DATABASE_URL", "sqlite:///convertiq.db")))
    secret_key: str = field(default_factory=lambda: os.getenv("CONVERTIQ_SECRET", "dev-only-secret-change-me"))
    cors_origins: tuple[str, ...] = field(default_factory=lambda: tuple(o.strip() for o in os.getenv("CONVERTIQ_CORS_ORIGINS", "http://localhost:3000").split(",") if o.strip()))
    public_api_url: str = field(default_factory=lambda: os.getenv("CONVERTIQ_PUBLIC_API_URL", "http://localhost:8000").rstrip("/"))
    gemini_api_key: str = field(default_factory=lambda: os.getenv("GEMINI_API_KEY", ""))
    google_api_key: str = field(default_factory=lambda: os.getenv("GOOGLE_API_KEY", ""))
    gemini_model: str = field(default_factory=lambda: os.getenv("CONVERTIQ_GEMINI_MODEL", "gemini-3.5-flash"))
    allow_private_fetch: bool = field(default_factory=lambda: os.getenv("CONVERTIQ_ALLOW_PRIVATE_FETCH", "") == "1")   # tests and local dev only
    worker_mode: str = field(default_factory=lambda: os.getenv("CONVERTIQ_WORKER", "embedded"))      # inline (tests) | embedded (thread in the API) | off (a separate worker service)
    crawl_delay: float = field(default_factory=lambda: float(os.getenv("CONVERTIQ_CRAWL_DELAY", "0.25")))      # seconds between two requests to the same store
    redis_url: str = field(default_factory=lambda: os.getenv("CONVERTIQ_REDIS_URL", os.getenv("REDIS_URL", "")))      # optional: shared rate limits and live traces across API replicas
    capture_enabled: bool = field(default_factory=lambda: os.getenv("CONVERTIQ_CAPTURE", "") == "1")    # only on the service that has a browser installed
    tts_model: str = field(default_factory=lambda: os.getenv("CONVERTIQ_TTS_MODEL", "gemini-2.5-flash-preview-tts"))
    google_client_id: str = field(default_factory=lambda: os.getenv("GOOGLE_CLIENT_ID", ""))          # optional: Search Console connection
    google_client_secret: str = field(default_factory=lambda: os.getenv("GOOGLE_CLIENT_SECRET", ""))
    web_url: str = field(default_factory=lambda: os.getenv("CONVERTIQ_WEB_URL", "http://localhost:3000").rstrip("/"))
    session_days: int = 14


def get_settings() -> Settings:
    return Settings()
