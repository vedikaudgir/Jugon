from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.ml.languages import SUPPORTED_XTTS_LANGUAGES


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "development"
    api_prefix: str = "/api"
    frontend_origins: str = (
        "http://localhost:5173,http://127.0.0.1:5173,"
        "http://localhost:5500,http://127.0.0.1:5500,"
        "http://localhost:8000,http://127.0.0.1:8000"
    )
    database_url: str = "postgresql+psycopg://voiceforge:voiceforge@localhost:5432/voiceforge"
    redis_url: str = "redis://localhost:6379/0"
    jwt_secret: str = "development-secret-change-this-before-deploying-32-chars"
    jwt_issuer: str = "voiceforge"
    access_token_minutes: int = 15
    refresh_token_days: int = 30
    reset_token_minutes: int = 30
    cookie_secure: bool = False
    cookie_samesite: str = "lax"
    upload_max_bytes: int = 50 * 1024 * 1024
    upload_max_duration_seconds: int = 300
    generation_text_max_length: int = 1000
    storage_backend: str = "local"
    local_storage_root: str = "./data"
    s3_bucket: str | None = None
    s3_region: str | None = None
    s3_endpoint_url: str | None = None
    s3_access_key_id: str | None = None
    s3_secret_access_key: str | None = None
    voice_model_path: str | None = None
    voice_model_device: str = "auto"
    voice_model_name: str = "tts_models/multilingual/multi-dataset/xtts_v2"
    voice_model_language: str = "en"
    voice_model_license_accepted: bool = False
    voice_model_cpu_threads: int = 4
    voice_reference_max_duration_seconds: int = 30
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_from: str | None = None
    smtp_starttls: bool = True
    password_reset_url: str = "http://localhost:8000/#/reset-password"

    @field_validator("cookie_samesite")
    @classmethod
    def validate_cookie_samesite(cls, value: str) -> str:
        normalized = value.lower()
        if normalized not in {"lax", "strict", "none"}:
            raise ValueError("COOKIE_SAMESITE must be lax, strict, or none")
        return normalized

    @field_validator("voice_model_device")
    @classmethod
    def validate_voice_model_device(cls, value: str) -> str:
        normalized = value.lower()
        if normalized not in {"auto", "cpu", "cuda"}:
            raise ValueError("VOICE_MODEL_DEVICE must be auto, cpu, or cuda")
        return normalized

    @field_validator("voice_model_language")
    @classmethod
    def validate_voice_model_language(cls, value: str) -> str:
        normalized = value.lower()
        if normalized not in SUPPORTED_XTTS_LANGUAGES:
            raise ValueError("VOICE_MODEL_LANGUAGE must be supported by XTTS-v2")
        return normalized

    @field_validator("voice_model_cpu_threads", "voice_reference_max_duration_seconds")
    @classmethod
    def validate_positive_model_limits(cls, value: int) -> int:
        if value < 1:
            raise ValueError("Voice model thread and duration settings must be positive")
        return value

    @property
    def cors_origins(self) -> list[str]:
        return [origin.strip() for origin in self.frontend_origins.split(",") if origin.strip()]

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() == "production"


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    if settings.is_production and (
        len(settings.jwt_secret) < 32 or settings.jwt_secret.startswith("development-")
    ):
        raise ValueError("JWT_SECRET must be a strong, unique secret in production")
    if settings.cookie_samesite == "none" and not settings.cookie_secure:
        raise ValueError("COOKIE_SECURE must be true when COOKIE_SAMESITE=none")
    return settings
