from pydantic import EmailStr, Field, field_validator

from app.schemas.common import APIModel, UserRead


class RegisterRequest(APIModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
    display_name: str | None = Field(default=None, max_length=120)
    terms_accepted: bool

    @field_validator("display_name")
    @classmethod
    def clean_display_name(cls, value: str | None) -> str | None:
        return value.strip() if value and value.strip() else None


class LoginRequest(APIModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class TokenData(APIModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserRead


class MessageData(APIModel):
    message: str


class ResetRequest(APIModel):
    email: EmailStr


class ResetConfirmRequest(APIModel):
    token: str = Field(min_length=32, max_length=256)
    password: str = Field(min_length=10, max_length=128)
