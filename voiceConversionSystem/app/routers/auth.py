import logging
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import APIRouter, Cookie, Depends, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.rate_limit import auth_rate_limit, password_reset_rate_limit
from app.core.responses import success
from app.core.security import (
    DUMMY_PASSWORD_HASH,
    create_token,
    decode_token,
    hash_identifier,
    hash_password,
    new_opaque_token,
    verify_password,
)
from app.database.session import get_db
from app.models.password_reset import PasswordResetToken
from app.models.refresh_token import RefreshToken
from app.models.user import User
from app.models.user_preferences import UserPreferences
from app.schemas.auth import LoginRequest, MessageData, RegisterRequest, ResetConfirmRequest, ResetRequest
from app.schemas.common import UserRead
from app.services.auth import create_session_tokens, find_refresh_session, revoke_all_sessions
from app.services.mailer import send_password_reset

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["authentication"])


def _set_refresh_cookie(response: Response, token: str, max_age: int) -> None:
    settings = get_settings()
    response.set_cookie(
        key="voiceforge_refresh",
        value=token,
        max_age=max_age,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        path="/api/auth",
    )


def _clear_refresh_cookie(response: Response) -> None:
    settings = get_settings()
    response.delete_cookie(
        "voiceforge_refresh",
        path="/api/auth",
        secure=settings.cookie_secure,
        httponly=True,
        samesite=settings.cookie_samesite,
    )


def _token_response(db: Session, user: User, response: Response) -> dict:
    access_token, refresh_token, _ = create_session_tokens(db, user)
    db.commit()
    _set_refresh_cookie(
        response,
        refresh_token,
        get_settings().refresh_token_days * 24 * 60 * 60,
    )
    return success(
        {
            "access_token": access_token,
            "token_type": "bearer",
            "expires_in": get_settings().access_token_minutes * 60,
            "user": UserRead.model_validate(user).model_dump(mode="json"),
        }
    )


@router.post("/register", status_code=201, dependencies=[Depends(auth_rate_limit)])
def register(payload: RegisterRequest, response: Response, db: Session = Depends(get_db)):
    if not payload.terms_accepted:
        raise AppError(422, "TERMS_REQUIRED", "Accept the terms before creating an account.")
    email = str(payload.email).lower()
    if db.scalar(select(User.id).where(User.email == email)):
        raise AppError(409, "EMAIL_ALREADY_REGISTERED", "An account with this email already exists.")
    user = User(
        email=email,
        password_hash=hash_password(payload.password),
        display_name=payload.display_name,
    )
    user.preferences = UserPreferences()
    db.add(user)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise AppError(409, "EMAIL_ALREADY_REGISTERED", "An account with this email already exists.") from exc
    return _token_response(db, user, response)


@router.post("/login", dependencies=[Depends(auth_rate_limit)])
def login(payload: LoginRequest, response: Response, db: Session = Depends(get_db)):
    email = str(payload.email).lower()
    user = db.scalar(select(User).where(User.email == email))
    password_ok = verify_password(
        payload.password, user.password_hash if user else DUMMY_PASSWORD_HASH
    )
    if user is None or not user.is_active or not password_ok:
        raise AppError(
            401,
            "INVALID_CREDENTIALS",
            "Email or password is incorrect.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return _token_response(db, user, response)


@router.post("/refresh")
def refresh(
    response: Response,
    refresh_cookie: str | None = Cookie(default=None, alias="voiceforge_refresh"),
    db: Session = Depends(get_db),
):
    if not refresh_cookie:
        raise AppError(401, "REFRESH_TOKEN_REQUIRED", "A valid refresh session is required.")
    try:
        payload = decode_token(refresh_cookie, "refresh")
    except jwt.InvalidTokenError as exc:
        _clear_refresh_cookie(response)
        raise AppError(401, "INVALID_REFRESH_TOKEN", "The refresh session is invalid or expired.") from exc
    session = find_refresh_session(db, payload["jti"])
    now = datetime.now(timezone.utc)
    if session is None:
        _clear_refresh_cookie(response)
        raise AppError(401, "INVALID_REFRESH_TOKEN", "The refresh session is invalid or expired.")
    if session.revoked_at is not None:
        revoke_all_sessions(db, session.user_id)
        db.commit()
        _clear_refresh_cookie(response)
        raise AppError(401, "REFRESH_TOKEN_REUSED", "This refresh session has already been used.")
    expiry = session.expires_at
    if expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=timezone.utc)
    if expiry <= now:
        session.revoked_at = now
        db.commit()
        _clear_refresh_cookie(response)
        raise AppError(401, "INVALID_REFRESH_TOKEN", "The refresh session is invalid or expired.")
    user = db.get(User, session.user_id)
    if user is None or not user.is_active or user.id != payload["sub"]:
        session.revoked_at = now
        db.commit()
        _clear_refresh_cookie(response)
        raise AppError(401, "INVALID_REFRESH_TOKEN", "The refresh session is invalid or expired.")
    session.revoked_at = now
    return _token_response(db, user, response)


@router.post("/logout")
def logout(
    response: Response,
    user: User = Depends(get_current_user),
    refresh_cookie: str | None = Cookie(default=None, alias="voiceforge_refresh"),
    db: Session = Depends(get_db),
):
    if refresh_cookie:
        try:
            payload = decode_token(refresh_cookie, "refresh")
            token_session = find_refresh_session(db, payload["jti"])
            if token_session and token_session.user_id == user.id and token_session.revoked_at is None:
                token_session.revoked_at = datetime.now(timezone.utc)
                db.commit()
        except jwt.InvalidTokenError:
            db.rollback()
    _clear_refresh_cookie(response)
    return success(MessageData(message="Signed out.").model_dump())


@router.post("/password-reset/request", dependencies=[Depends(password_reset_rate_limit)])
def request_password_reset(payload: ResetRequest, db: Session = Depends(get_db)):
    settings = get_settings()
    if not settings.smtp_host or not settings.smtp_from:
        raise AppError(
            503,
            "EMAIL_NOT_CONFIGURED",
            "Password reset delivery is unavailable because email is not configured.",
        )
    user = db.scalar(select(User).where(User.email == str(payload.email).lower()))
    if user is not None and user.is_active:
        raw_token = new_opaque_token()
        reset = PasswordResetToken(
            user_id=user.id,
            token_hash=hash_identifier(raw_token),
            expires_at=datetime.now(timezone.utc)
            + timedelta(minutes=settings.reset_token_minutes),
        )
        db.add(reset)
        db.commit()
        try:
            send_password_reset(user.email, raw_token)
        except AppError:
            reset.used_at = datetime.now(timezone.utc)
            db.commit()
            raise
    return success(
        MessageData(
            message="If the account exists, password reset instructions have been sent."
        ).model_dump()
    )


@router.post("/password-reset/confirm", dependencies=[Depends(password_reset_rate_limit)])
def confirm_password_reset(payload: ResetConfirmRequest, db: Session = Depends(get_db)):
    reset = db.scalar(
        select(PasswordResetToken)
        .where(PasswordResetToken.token_hash == hash_identifier(payload.token))
        .with_for_update()
    )
    now = datetime.now(timezone.utc)
    if reset is None or reset.used_at is not None:
        raise AppError(400, "INVALID_RESET_TOKEN", "The password reset link is invalid or has already been used.")
    expires_at = reset.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at <= now:
        reset.used_at = now
        db.commit()
        raise AppError(400, "RESET_TOKEN_EXPIRED", "The password reset link has expired.")
    user = db.get(User, reset.user_id)
    if user is None or not user.is_active:
        raise AppError(400, "INVALID_RESET_TOKEN", "The password reset link is invalid or has already been used.")
    user.password_hash = hash_password(payload.password)
    reset.used_at = now
    revoke_all_sessions(db, user.id)
    db.commit()
    return success(MessageData(message="Password updated. You can now sign in.").model_dump())
