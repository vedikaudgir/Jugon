from pydantic import EmailStr, Field, field_validator

from app.schemas.common import APIModel, PreferencesRead, ProfileRead, UserRead


class ProfileUpdate(APIModel):
    email: EmailStr | None = None
    display_name: str | None = Field(default=None, max_length=120)

    @field_validator("display_name")
    @classmethod
    def clean_display_name(cls, value: str | None) -> str | None:
        return value.strip() if value and value.strip() else None


class PasswordChange(APIModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=10, max_length=128)


class PasswordConfirmation(APIModel):
    current_password: str = Field(min_length=1, max_length=128)


class PreferencesUpdate(APIModel):
    theme: str | None = Field(default=None, pattern="^(dark|light|system)$")
    email_notifications: bool | None = None


class ProfileResponse(APIModel):
    user: ProfileRead
