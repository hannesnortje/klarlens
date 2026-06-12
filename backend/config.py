"""
Centralized application configuration.

All environment-driven settings are declared here once and imported as `settings`
everywhere else, replacing scattered `os.getenv()` calls. Values load from process
environment variables (as injected by docker-compose) and, for local development,
from a `.env` file at the backend directory or repository root.
"""
import logging
from functools import lru_cache
from typing import Annotated, ClassVar, List

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

logger = logging.getLogger(__name__)

# Default browser origins allowed when CORS_ORIGINS is not explicitly set.
_DEFAULT_CORS_ORIGINS = [
    "http://localhost:6173",
    "http://127.0.0.1:6173",
    "http://localhost:9080",
]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # Look for a .env next to the backend, then fall back to the repo root.
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- Environment ---
    environment: str = "development"

    # --- Storage / infra ---
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/klarlens"
    redis_url: str = "redis://localhost:6379/0"

    # --- HTTP / CORS ---
    # Accepts a comma-separated string (env) or a list. NoDecode keeps
    # pydantic-settings from JSON-decoding the raw env value (an empty or
    # comma-separated CORS_ORIGINS would otherwise raise) — the validator
    # below parses it instead.
    cors_origins: Annotated[List[str], NoDecode] = list(_DEFAULT_CORS_ORIGINS)

    # --- Cryptography (PII mappings + credentials at rest) ---
    aes_encryption_key: str = ""

    # --- Authentication (JWT) ---
    jwt_secret: str = ""
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60 * 12  # 12 hours
    # Bootstrap admin account, seeded on first init if no users exist.
    admin_email: str = "admin@klarlens.local"
    admin_password: str = ""

    # --- PII anonymisation (Presidio / spaCy NER models) ---
    # Medium models by default; switch to *_lg for maximum recall if the
    # deployment machine has the RAM (~1.2 GB extra).
    pii_model_en: str = "en_core_web_md"
    pii_model_de: str = "de_core_news_md"

    # --- LLM / data sovereignty ---
    llm_mode: str = "online"  # online | local | hybrid
    gemini_api_key: str = ""
    ollama_url: str = "http://localhost:11434"
    local_model: str = "gemma2"
    local_embedding_model: str = "nomic-embed-text"

    # --- Google OAuth ---
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://localhost:9080/api/v1/sources/oauth/google/callback"
    frontend_url: str = "http://localhost:6173"

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, v):
        if isinstance(v, str):
            parts = [o.strip() for o in v.split(",") if o.strip()]
            # Empty/blank env value falls back to the sensible defaults.
            return parts or list(_DEFAULT_CORS_ORIGINS)
        return v

    @property
    def is_production(self) -> bool:
        return self.environment.lower() in ("production", "prod")

    # Stable, well-known dev fallbacks so the app boots out-of-the-box, while
    # refusing to run with insecure defaults in production.
    DEV_JWT_SECRET: ClassVar[str] = "dev-insecure-jwt-secret-change-me"
    DEV_ADMIN_PASSWORD: ClassVar[str] = "klarlens-dev"

    def effective_jwt_secret(self) -> str:
        if self.jwt_secret:
            return self.jwt_secret
        if self.is_production:
            raise RuntimeError(
                "JWT_SECRET must be set in production. Generate one with: "
                "python -c 'import secrets; print(secrets.token_urlsafe(48))'"
            )
        logger.warning("JWT_SECRET not set; using insecure development secret.")
        return self.DEV_JWT_SECRET

    def effective_admin_password(self) -> str:
        if self.admin_password:
            return self.admin_password
        if self.is_production:
            raise RuntimeError("ADMIN_PASSWORD must be set in production to seed the admin user.")
        logger.warning("ADMIN_PASSWORD not set; seeding admin with insecure development password.")
        return self.DEV_ADMIN_PASSWORD


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
