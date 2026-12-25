"""Application configuration loaded from environment variables."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore", case_sensitive=False)

    app_name: str = "PHOTO OSINT ARENA"
    app_version: str = "1.0.0"
    environment: Literal["development", "test", "production"] = "development"
    api_v1_prefix: str = "/api/v1"

    # Public URL of the backend. Used to build locally signed media URLs.
    public_base_url: str = "http://localhost:8000"

    # Database. Supabase PostgreSQL URLs are converted to the psycopg driver automatically.
    # SQLite is supported for local testing only.
    database_url: str = "sqlite:///./photo_osint_arena.db"
    database_echo: bool = False

    # Authentication
    secret_key: str = "dev-only-change-this-secret-key-before-production-use"
    jwt_algorithm: str = "HS256"
    jwt_issuer: str = "photo-osint-arena"
    access_token_expire_minutes: int = 480
    login_max_attempts: int = 5
    login_window_seconds: int = 300

    # CORS (comma-separated origins)
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000,http://localhost:5500,http://127.0.0.1:5500"
    trusted_hosts: str = "*"

    # Private image storage. "auto" uses Supabase when URL + service role key are set, else local disk.
    storage_backend: Literal["auto", "supabase", "local"] = "auto"
    supabase_url: str = ""
    supabase_service_role_key: str = ""
    supabase_storage_bucket: str = "challenge-images"
    signed_url_ttl_seconds: int = 900
    local_storage_dir: Path = Path("./storage_data")

    # Upload limits and request limits
    max_image_bytes: int = 8 * 1024 * 1024
    max_request_bytes: int = 12 * 1024 * 1024
    signed_url_secret: str = ""  # defaults to secret_key

    # First-run bootstrap admin. Remove these variables after the first successful start.
    bootstrap_admin_email: str = ""
    bootstrap_admin_username: str = ""
    bootstrap_admin_password: str = ""
    bootstrap_admin_name: str = "Competition Administrator"

    @field_validator("database_url")
    @classmethod
    def _normalise_database_url(cls, value: str) -> str:
        value = value.strip()
        if value.startswith("postgres://"):
            return "postgresql+psycopg://" + value[len("postgres://"):]
        if value.startswith("postgresql://"):
            return "postgresql+psycopg://" + value[len("postgresql://"):]
        return value

    @field_validator("public_base_url")
    @classmethod
    def _strip_trailing_slash(cls, value: str) -> str:
        return value.rstrip("/")

    @field_validator("supabase_url")
    @classmethod
    def _strip_supabase_slash(cls, value: str) -> str:
        return value.strip().rstrip("/")

    @model_validator(mode="after")
    def _production_safety(self) -> "Settings":
        if self.environment == "production":
            if len(self.secret_key) < 32 or self.secret_key.startswith("dev-only"):
                raise ValueError("SECRET_KEY must be a random value of at least 32 characters in production.")
            if self.database_url.startswith("sqlite"):
                raise ValueError("DATABASE_URL must point to PostgreSQL (Supabase) in production.")
            if not self.trusted_host_list or self.trusted_host_list == ["*"]:
                raise ValueError("TRUSTED_HOSTS must be set to specific hostnames in production.")
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip().rstrip("/") for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def trusted_host_list(self) -> list[str]:
        return [host.strip() for host in self.trusted_hosts.split(",") if host.strip()]

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def uses_supabase_storage(self) -> bool:
        if self.storage_backend == "supabase":
            return True
        if self.storage_backend == "local":
            return False
        return bool(self.supabase_url and self.supabase_service_role_key)

    @property
    def media_signing_secret(self) -> str:
        return self.signed_url_secret or self.secret_key


@lru_cache
def get_settings() -> Settings:
    return Settings()
