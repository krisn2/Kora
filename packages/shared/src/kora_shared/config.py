"""Application settings loaded from environment variables."""

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed runtime configuration for API, worker, voice engine, and storage."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: Literal["development", "staging", "production"] = "development"
    log_level: str = "INFO"
    public_base_url: str = "http://localhost:8000"
    cors_origins: str = "http://localhost:5173,http://localhost:8000"

    # Mock toggle
    mock_providers: bool = True
    demo_llm_use_live: bool = False

    # Seeded local demo account (idempotent on startup)
    seed_demo_user: bool = True
    demo_user_email: str = "demo@kora.local"
    demo_user_password: str = "DemoPass123!"
    demo_org_name: str = "Demo Agency"

    # Storage & state
    storage_backend: Literal["mongo", "memory"] = "mongo"
    mongodb_uri: str = "mongodb://localhost:27017"
    mongodb_db: str = "kora"
    redis_url: str = ""

    # Auth
    jwt_secret: str = Field(default="dev-secret-change-me-in-production-at-least-32-bytes")
    jwt_algorithm: str = "HS256"
    jwt_access_ttl_seconds: int = 900
    jwt_refresh_ttl_seconds: int = 604800
    admin_api_key: str = "kora-dev-admin-key"
    credential_encryption_key: str = ""

    # LLM
    llm_model: str = "groq/llama-3.3-70b-versatile"
    llm_fallback_models: str = "gemini/gemini-2.5-flash"
    groq_api_key: str = ""
    gemini_api_key: str = ""
    openai_api_key: str = ""
    embedding_model: str = "gemini/text-embedding-004"

    # Voice providers
    stt_provider: Literal["deepgram", "sarvam", "elevenlabs"] = "deepgram"
    tts_provider: Literal["cartesia", "elevenlabs", "sarvam"] = "cartesia"
    deepgram_api_key: str = ""
    cartesia_api_key: str = ""
    elevenlabs_api_key: str = ""
    sarvam_api_key: str = ""

    # Telephony
    telephony_provider: Literal["twilio", "plivo", "exotel"] = "twilio"
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_phone_number: str = ""
    plivo_auth_id: str = ""
    plivo_auth_token: str = ""
    exotel_sid: str = ""
    exotel_api_key: str = ""
    exotel_api_token: str = ""
    exotel_subdomain: str = "api.exotel.com"

    # Observability
    tracing_enabled: bool = False
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_host: str = "http://localhost:3100"

    # Compliance
    recording_disclosure_enabled: bool = True
    recording_disclosure_text: str = ""
    bypass_compliance: bool = False

    # Draining
    drain_max_wait_seconds: int = 600

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def llm_fallback_model_list(self) -> list[str]:
        return [m.strip() for m in self.llm_fallback_models.split(",") if m.strip()]


@lru_cache
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()

