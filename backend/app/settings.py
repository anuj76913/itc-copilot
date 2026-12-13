"""Application settings, read from environment variables (and an optional .env file).

Defaults are safe for local development. Organisation-level settings stored in the
database (Phase 1+) override the reconciliation defaults below.
"""

from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # .env in the working directory, or in the project root when running from backend/.
    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"), env_file_encoding="utf-8", extra="ignore"
    )

    # "demo": a public showcase with synthetic sample data only (deployment-plan.md). No
    # sign-in (everyone is one demo admin), samples on, AI off, HTTPS-only cookies.
    app_env: Literal["local", "test", "demo", "staging", "production"] = "local"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    app_version: str = "0.1.0"

    database_url: str = "sqlite:///./local.db"

    # Built React app to serve from this server (Render). Empty: pages come from Vite / nginx.
    frontend_dist: str = ""

    # Groq / AI layer (arch 8.3). Used from Phase 4.
    groq_api_key: SecretStr | None = None
    groq_primary_model: str = "openai/gpt-oss-120b"
    groq_secondary_model: str = "openai/gpt-oss-20b"
    groq_reasoning_effort: Literal["low", "medium", "high"] = "medium"
    ai_enabled: bool = False
    ai_concurrency: int = Field(default=4, ge=1, le=32)
    ai_requests_per_minute: int = Field(default=30, ge=1)
    # Groq free tier for gpt-oss models: 8,000 tokens per minute (raise for paid tiers).
    ai_tokens_per_minute: int = Field(default=8_000, ge=1_000)
    ai_timeout_seconds: float = Field(default=30.0, gt=0)
    ai_max_retries: int = Field(default=2, ge=0, le=5)
    ai_temperature: float = Field(default=0.2, ge=0, le=2)
    ai_max_completion_tokens: int = Field(default=2000, ge=256)

    # Reconciliation defaults (arch 6.4; decision D1)
    amount_tolerance: Decimal = Decimal("10.00")
    small_diff_max_abs: Decimal = Decimal("1000.00")
    small_diff_max_pct: Decimal = Decimal("1.0")
    unmatched_warning_share: float = Field(default=0.40, ge=0, le=1)

    # File limits (arch 6.1; decision D10)
    max_upload_mb: int = Field(default=25, gt=0)
    max_rows_per_file: int = Field(default=50_000, gt=0)

    # Runs with more invoices (books + portal) than this are matched in the background (PRF-01).
    match_background_threshold: int = Field(default=20_000, gt=0)

    # Raw uploads, stored unchanged under generated IDs (SEC-03).
    upload_dir: str = "./uploads"

    # Built-in sample data (synthetic) that reviewers can load or download from the Import
    # page. Off in production unless switched on.
    samples_dir: str = str(Path(__file__).resolve().parents[2] / "samples")
    demo_samples: bool | None = None

    # ITC claim deadline (PER-05; draft rule pending CA decision D9): ITC for a financial
    # year can be claimed until this day after the year ends; warn this many days before.
    itc_deadline_month: int = Field(default=11, ge=1, le=12)
    itc_deadline_day: int = Field(default=30, ge=1, le=31)
    itc_deadline_warn_days: int = Field(default=60, ge=0, le=365)

    # Sign-in (SEC-04). Off for local single-user use, tests and the public demo; always on
    # in staging and production (the app refuses to start otherwise).
    auth_enabled: bool | None = None
    session_hours: int = Field(default=12, ge=1, le=24 * 14)
    # Mark the session cookie Secure (HTTPS only). Defaults to on outside local/test.
    cookie_secure: bool | None = None

    @field_validator("database_url", mode="before")
    @classmethod
    def _psycopg_driver(cls, value: object) -> object:
        """Hosts such as Render give postgresql:// or postgres:// URLs; this app uses the
        psycopg 3 driver, which SQLAlchemy needs spelled out (deployment-plan C4)."""
        if isinstance(value, str):
            for prefix in ("postgresql://", "postgres://"):
                if value.startswith(prefix):
                    return "postgresql+psycopg://" + value[len(prefix) :]
        return value

    @field_validator("auth_enabled", "cookie_secure", "demo_samples", mode="before")
    @classmethod
    def _empty_means_automatic(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    @property
    def samples_enabled(self) -> bool:
        if self.demo_samples is None:
            return self.app_env != "production"
        return self.demo_samples

    @property
    def auth_required(self) -> bool:
        if self.auth_enabled is None:
            return self.app_env in ("staging", "production")
        return self.auth_enabled

    @property
    def secure_cookies(self) -> bool:
        if self.cookie_secure is None:
            return self.app_env in ("demo", "staging", "production")
        return self.cookie_secure


@lru_cache
def get_settings() -> Settings:
    return Settings()
