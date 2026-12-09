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
    gemini_model: str = field(default_factory=lambda: os.getenv("CONVERTIQ_GEMINI_MODEL", "gemini-3.5-flash"))
    free_agent_runs: int = field(default_factory=lambda: int(os.getenv("CONVERTIQ_FREE_AGENT_RUNS", "20")))   # AI agent runs per user per month on the shared key
    allow_private_fetch: bool = field(default_factory=lambda: os.getenv("CONVERTIQ_ALLOW_PRIVATE_FETCH", "") == "1")   # tests and local dev only
    session_days: int = 14


def get_settings() -> Settings:
    return Settings()
