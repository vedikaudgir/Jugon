from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class APIModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class UserRead(APIModel):
    id: str
    email: str
    display_name: str | None
    role: str
    created_at: datetime


class PreferencesRead(APIModel):
    theme: str
    email_notifications: bool


class ProfileRead(UserRead):
    preferences: PreferencesRead | None = None


class HealthRead(APIModel):
    status: str
    checks: dict[str, str]
    model_available: bool


class PaginatedMeta(APIModel):
    limit: int
    offset: int
    total: int


class ErrorPayload(APIModel):
    code: str
    message: str
    data: dict[str, Any] | None = None
