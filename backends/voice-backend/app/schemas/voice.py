from datetime import datetime

from pydantic import Field

from app.schemas.common import APIModel


class VoiceRename(APIModel):
    name: str = Field(min_length=1, max_length=160)


class VoiceSampleRead(APIModel):
    id: str
    name: str
    mime_type: str
    format: str
    size_bytes: int
    duration_seconds: int
    consent_confirmed: bool
    consent_confirmed_at: datetime | None
    created_at: datetime
    preview_url: str
