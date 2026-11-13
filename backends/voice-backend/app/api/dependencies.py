from collections.abc import Generator

import jwt
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core.security import decode_token
from app.database.session import get_db
from app.models.user import User

bearer_scheme = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None:
        raise AppError(
            401,
            "AUTHENTICATION_REQUIRED",
            "A valid access token is required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        payload = decode_token(credentials.credentials, "access")
    except jwt.InvalidTokenError as exc:
        raise AppError(
            401,
            "INVALID_ACCESS_TOKEN",
            "The access token is invalid or expired.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    user = db.scalar(select(User).where(User.id == payload["sub"]))
    if user is None or not user.is_active:
        raise AppError(
            401,
            "INVALID_ACCESS_TOKEN",
            "The access token is invalid or expired.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def get_owned_voice(db: Session, voice_id: str, owner_id: str):
    from app.models.voice_sample import VoiceSample

    voice = db.scalar(
        select(VoiceSample).where(
            VoiceSample.id == voice_id,
            VoiceSample.owner_id == owner_id,
        )
    )
    if voice is None:
        raise AppError(404, "VOICE_NOT_FOUND", "Voice sample was not found.")
    return voice


def get_owned_generation(db: Session, generation_id: str, owner_id: str):
    from app.models.generation import Generation

    generation = db.scalar(
        select(Generation).where(
            Generation.id == generation_id,
            Generation.owner_id == owner_id,
        )
    )
    if generation is None:
        raise AppError(404, "GENERATION_NOT_FOUND", "Generation was not found.")
    return generation
