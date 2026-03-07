"""
config.py - Application configuration using Pydantic Settings
Loads from environment variables / .env file
"""
from pydantic_settings import BaseSettings
from functools import lru_cache
from typing import Optional


class Settings(BaseSettings):
    # App
    app_name: str = "AI Resume Analyzer"
    app_version: str = "1.0.0"
    environment: str = "development"
    debug: bool = False
    # Comma-separated list of allowed origins.
    # Use "*" to allow all (needed for Vercel preview deployments).
    allowed_origins: str = "*"

    # Database — optional so app can start without DB for health checks
    database_url: str = ""

    # OpenAI
    openai_api_key: str = ""

    # Security
    secret_key: str = "changeme-at-least-32-chars-long!!"
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 1440  # 24 hours

    # Redis — optional, app degrades gracefully without it
    redis_url: str = "redis://localhost:6379/0"

    # Azure Storage (optional)
    azure_storage_connection_string: str = ""
    azure_storage_container: str = "resumes"

    # Upload settings
    max_upload_size_mb: int = 10
    upload_timeout_seconds: int = 120

    model_config = {
        "env_file": ".env",
        "case_sensitive": False,
        "extra": "ignore",   # ignore unknown env vars — prevents crash on Vercel/Railway
    }

    @property
    def cors_origins(self) -> list[str]:
        raw = self.allowed_origins.strip()
        if raw == "*":
            return ["*"]
        return [o.strip() for o in raw.split(",") if o.strip()]

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_size_mb * 1024 * 1024


@lru_cache()
def get_settings() -> Settings:
    return Settings()
