from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import create_token, hash_identifier
from app.models.refresh_token import RefreshToken
from app.models.user import User


def create_session_tokens(db: Session, user: User) -> tuple[str, str, datetime]:
    settings = get_settings()
    refresh_token, jti, expiry = create_token(
        user.id, "refresh", timedelta(days=settings.refresh_token_days)
    )
    db.add(
        RefreshToken(
            user_id=user.id,
            jti_hash=hash_identifier(jti),
            expires_at=expiry,
        )
    )
    db.flush()
    access_token, _, _ = create_token(
        user.id, "access", timedelta(minutes=settings.access_token_minutes)
    )
    return access_token, refresh_token, expiry


def find_refresh_session(db: Session, jti: str) -> RefreshToken | None:
    return db.scalar(
        select(RefreshToken).where(RefreshToken.jti_hash == hash_identifier(jti))
    )


def revoke_all_sessions(db: Session, user_id: str) -> None:
    now = datetime.now(timezone.utc)
    tokens = db.scalars(
        select(RefreshToken).where(
            RefreshToken.user_id == user_id,
            RefreshToken.revoked_at.is_(None),
        )
    ).all()
    for token in tokens:
        token.revoked_at = now
