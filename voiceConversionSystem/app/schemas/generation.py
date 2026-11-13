from datetime import datetime

from pydantic import Field, field_validator

from app.ml.languages import SUPPORTED_XTTS_LANGUAGES
from app.schemas.common import APIModel


class GenerationCreate(APIModel):
    voice_sample_id: str = Field(min_length=36, max_length=36)
    text: str = Field(min_length=1, max_length=1000)
    language: str | None = Field(default=None, min_length=2, max_length=5)

    @field_validator("text")
    @classmethod
    def clean_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Text cannot be blank")
        return cleaned

    @field_validator("language")
    @classmethod
    def clean_language(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.lower()
        if normalized not in SUPPORTED_XTTS_LANGUAGES:
            supported = ", ".join(sorted(SUPPORTED_XTTS_LANGUAGES))
            raise ValueError(f"Language must be one of: {supported}")
        return normalized


class GenerationRead(APIModel):
    id: str
    voice_sample_id: str | None
    text: str
    language: str | None
    status: str
    error_code: str | None
    error_message: str | None
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None
    output_mime_type: str | None
    output_size_bytes: int | None
    output_duration_seconds: int | None
    audio_url: str | None
    download_url: str | None
