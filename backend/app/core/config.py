"""Application configuration, loaded from environment variables (see .env.example)."""

from functools import lru_cache
from pathlib import Path
from typing import Annotated

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # --- General ---------------------------------------------------------
    APP_NAME: str = "ResumeExtractor"
    ENVIRONMENT: str = "development"  # development | test | production
    LOG_LEVEL: str = "INFO"
    SECRET_KEY: str = Field(default="", description="JWT signing secret. REQUIRED in production.")
    FRONTEND_URL: str = "http://localhost:3000"
    CORS_ORIGINS: Annotated[list[str], NoDecode] = Field(default_factory=lambda: ["http://localhost:3000"])

    # --- Database / queue --------------------------------------------------
    DATABASE_URL: str = "postgresql+psycopg://resume:resume@localhost:5434/resumeextractor"
    REDIS_URL: str = "redis://localhost:6380/0"
    CELERY_BROKER_URL: str | None = None
    CELERY_RESULT_BACKEND: str | None = None
    CELERY_TASK_ALWAYS_EAGER: bool = False
    WORKER_CONCURRENCY: int = 4
    TASK_MAX_RETRIES: int = 3
    STALE_PROCESSING_MINUTES: int = 15

    # --- Auth / sessions ---------------------------------------------------
    ACCESS_TOKEN_TTL_MINUTES: int = 60 * 12
    PASSWORD_RESET_TTL_MINUTES: int = 30
    SESSION_COOKIE_NAME: str = "re_session"
    CSRF_COOKIE_NAME: str = "re_csrf"
    COOKIE_SECURE: bool = False
    COOKIE_SAMESITE: str = "lax"
    PASSWORD_MIN_LENGTH: int = 10

    # Bootstrap the first super admin on startup (only if no users exist).
    INITIAL_ADMIN_EMAIL: str | None = None
    INITIAL_ADMIN_PASSWORD: str | None = None
    INITIAL_ORG_NAME: str = "Default Organization"

    # --- Rate limiting -----------------------------------------------------
    RATE_LIMIT_ENABLED: bool = True
    RATE_LIMIT_LOGIN_PER_MINUTE: int = 10
    RATE_LIMIT_API_PER_MINUTE: int = 600
    RATE_LIMIT_UPLOAD_PER_MINUTE: int = 120

    # --- Storage & uploads -------------------------------------------------
    STORAGE_DIR: Path = Path("./storage")
    MAX_UPLOAD_FILE_SIZE_MB: int = 200
    MAX_RESUME_FILE_SIZE_MB: int = 20
    MAX_FILES_PER_REQUEST: int = 200
    ARCHIVE_MAX_DEPTH: int = 3
    ARCHIVE_MAX_ENTRIES: int = 5000
    ARCHIVE_MAX_TOTAL_UNCOMPRESSED_MB: int = 2048
    ARCHIVE_MAX_COMPRESSION_RATIO: int = 200
    TEMP_FILE_MAX_AGE_MINUTES: int = 60
    EXPORT_RETENTION_DAYS: int = 7

    # --- Malware scanning (integration point) ------------------------------
    MALWARE_SCANNER: str = "none"  # none | clamav
    CLAMAV_HOST: str = "clamav"
    CLAMAV_PORT: int = 3310

    # --- Extraction ------------------------------------------------------
    DEFAULT_PHONE_REGION: str = "MY"
    REVIEW_CONFIDENCE_THRESHOLD: float = 0.6
    MAX_TEXT_CHARS: int = 200_000

    # --- AI-assisted extraction -------------------------------------------
    AI_PROVIDER: str = "none"  # none | openai
    AI_FALLBACK_THRESHOLD: float = 0.6
    OPENAI_API_KEY: str | None = None
    OPENAI_BASE_URL: str = "https://api.openai.com/v1"
    OPENAI_MODEL: str = "gpt-4o-mini"
    AI_TIMEOUT_SECONDS: float = 30.0
    AI_MAX_INPUT_CHARS: int = 12_000

    # --- Email (password reset) --------------------------------------------
    SMTP_HOST: str | None = None
    SMTP_PORT: int = 587
    SMTP_USERNAME: str | None = None
    SMTP_PASSWORD: str | None = None
    SMTP_FROM: str = "no-reply@resumeextractor.local"
    SMTP_STARTTLS: bool = True

    # --- Email campaigns ----------------------------------------------------
    EMAIL_MAX_RECIPIENTS: int = 5000          # rows per recipients spreadsheet
    EMAIL_MAX_SPREADSHEET_MB: int = 10
    EMAIL_SEND_DELAY_SECONDS: float = 1.0     # pause between messages, to stay friendly with mail servers
    EMAIL_DEFAULT_DAILY_LIMIT: int = 500      # per SMTP account, rolling 24 hours
    EMAIL_SMTP_TIMEOUT_SECONDS: float = 30.0

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def _split_origins(cls, v):
        if isinstance(v, str) and not v.startswith("["):
            return [o.strip() for o in v.split(",") if o.strip()]
        return v

    @property
    def broker_url(self) -> str:
        return self.CELERY_BROKER_URL or self.REDIS_URL

    @property
    def result_backend(self) -> str:
        return self.CELERY_RESULT_BACKEND or self.REDIS_URL

    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT == "production"

    def validate_runtime(self) -> None:
        if self.is_production:
            if len(self.SECRET_KEY) < 32:
                raise RuntimeError("SECRET_KEY must be set to a random value of at least 32 chars in production")
            if not self.COOKIE_SECURE:
                raise RuntimeError("COOKIE_SECURE must be true in production")
        if not self.SECRET_KEY:
            # Development convenience only: a per-process random key (sessions reset on restart).
            import secrets

            object.__setattr__(self, "SECRET_KEY", secrets.token_urlsafe(48))


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    s.validate_runtime()
    return s


settings = get_settings()
