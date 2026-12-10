from functools import lru_cache
from typing import Literal, Self

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from fw.rules.countries import validate_country_code


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_ENV: Literal["local", "staging", "production"] = "local"
    # One of ``fw.rules.countries.COUNTRY_CODES`` (checked below).
    DEPLOYMENT_COUNTRY: str = "AE"

    DATABASE_URL: str = "postgresql+asyncpg://fw_app:fw_secret@localhost:5432/fw_db"
    DATABASE_MIGRATOR_URL: str = (
        "postgresql+asyncpg://fw_migrator:fw_migrator_secret@localhost:5432/fw_db"
    )

    @field_validator("DEPLOYMENT_COUNTRY")
    @classmethod
    def known_deployment_country(cls, v: str) -> str:
        return validate_country_code(v)

    @field_validator("DATABASE_URL", "DATABASE_MIGRATOR_URL", mode="before")
    @classmethod
    def normalize_database_urls(cls, v: str) -> str:
        if isinstance(v, str):
            if v.startswith("postgres://"):
                return v.replace("postgres://", "postgresql+asyncpg://", 1)
            if v.startswith("postgresql://") and not v.startswith("postgresql+asyncpg://"):
                return v.replace("postgresql://", "postgresql+asyncpg://", 1)
        return v

    JWT_SECRET: str = "insecure-dev-secret-key-change-in-production-min-32-bytes"
    ACCESS_TOKEN_MINUTES: int = 60
    REFRESH_TOKEN_DAYS: int = 30
    # Absolute session limit (audit M7, doc 14): a sign-in lasts at most this long, however often
    # it is refreshed; then the person signs in again. Phones get longer: workers sign in on
    # their own bound device.
    SESSION_MAX_DAYS_WEB: int = 30
    SESSION_MAX_DAYS_MOBILE: int = 90
    CORS_ORIGINS: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:3000",
            "http://localhost:5173",
            "http://localhost:8080",
            "http://127.0.0.1:8080",
            "http://localhost:8085",
            "http://127.0.0.1:8085",
            "http://localhost:4173",
        ]
    )

    FILE_STORAGE_BACKEND: str = "local"
    LOCAL_STORAGE_PATH: str = "./storage"
    ARCHIVE_STORAGE_PATH: str = "./storage/archives"
    ARCHIVE_ENCRYPTION_KEY: str = "insecure-dev-archive-encryption-key-min-32-chars-ok"
    # Earlier archive keys, newest first (JSON list). Restores try the current key, then these,
    # so the key can be rotated without losing old archives; new archives use the current key.
    ARCHIVE_ENCRYPTION_PREVIOUS_KEYS: list[str] = Field(default_factory=list)
    RATE_LIMIT_LOGIN_MAX_ATTEMPTS: int = 5
    RATE_LIMIT_LOGIN_WINDOW_MINUTES: int = 15

    # Single-process hosting (Render): the API process also runs the timed jobs of
    # fw.worker. An advisory lock keeps one runner active anywhere; production keeps the
    # separate worker container and leaves this false (runbook 09).
    RUN_SCHEDULER_IN_API: bool = False

    LOG_LEVEL: str = "INFO"

    # Database connections per process (each API worker and the worker container has its own
    # pool). The VPS stack sets smaller pools so every process fits under max_connections.
    DB_POOL_SIZE: int = 20
    DB_MAX_OVERFLOW: int = 20
    # The longest one SQL statement of the app may run (audit M7, doc 14); 0 turns it off.
    # The yearly archive and the retention purge raise it for their own transaction.
    DB_STATEMENT_TIMEOUT_SECONDS: int = 30

    # Uploaded workbooks (audit M5, doc 14): the request body, and what the .xlsx unpacks to.
    UPLOAD_MAX_MB: int = 10

    # Speed measuring (Batch 9): Server-Timing header and a request_timing log line per request.
    # Dev and staging only; ignored when APP_ENV is production (fw/core/perf.py).
    PERF_TIMING_ENABLED: bool = False
    PERF_SLOW_QUERY_MS: int = 100

    @model_validator(mode="after")
    def refuse_development_secrets(self) -> Self:
        """Audit 2026-12-01 H5: staging and production refuse to start with a development,
        empty or short JWT_SECRET or ARCHIVE_ENCRYPTION_KEY (the defaults are public)."""
        if self.APP_ENV == "local":
            return self
        problems = [
            problem
            for name in ("JWT_SECRET", "ARCHIVE_ENCRYPTION_KEY")
            if (problem := secret_problem(name, getattr(self, name)))
        ]
        if problems:
            raise ValueError(
                f"APP_ENV={self.APP_ENV} refuses to start: "
                + "; ".join(problems)
                + ". Set each to a long random value, for example the output of "
                '`python -c "import secrets; print(secrets.token_urlsafe(48))"` '
                "(runbook 09)."
            )
        return self


MIN_SECRET_LENGTH = 32

# Values committed to this public repository (defaults and docker-compose development values).
DEVELOPMENT_SECRETS = frozenset(
    {
        "insecure-dev-secret-key-change-in-production-min-32-bytes",
        "insecure-dev-archive-encryption-key-min-32-chars-ok",
    }
)


def secret_problem(name: str, value: str | None) -> str | None:
    """Why ``value`` can't be used as ``name`` outside local development, or None."""
    v = (value or "").strip()
    if not v:
        return f"{name} is not set"
    if v in DEVELOPMENT_SECRETS or "insecure-dev" in v or "change-in-production" in v:
        return f"{name} is a development value"
    if len(v) < MIN_SECRET_LENGTH:
        return f"{name} is shorter than {MIN_SECRET_LENGTH} characters"
    return None


@lru_cache
def get_settings() -> Settings:
    return Settings()
