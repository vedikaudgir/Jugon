from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user
from app.core.errors import AppError
from app.core.responses import success
from app.core.security import hash_password, verify_password
from app.database.session import get_db
from app.models.user import User
from app.models.user_preferences import UserPreferences
from app.schemas.common import ProfileRead, UserRead
from app.schemas.user import (
    PasswordChange,
    PasswordConfirmation,
    PreferencesUpdate,
    ProfileUpdate,
)
from app.services.auth import revoke_all_sessions
from app.services.storage import get_storage
from app.core.errors import StorageError

router = APIRouter(prefix="/users", tags=["users"])


@router.get("/me")
def get_me(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    preferences = db.scalar(select(UserPreferences).where(UserPreferences.user_id == user.id))
    profile = ProfileRead.model_validate(
        {
            **UserRead.model_validate(user).model_dump(),
            "preferences": preferences,
        }
    )
    return success(profile.model_dump(mode="json"))


@router.patch("/me")
def update_me(
    payload: ProfileUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    changes = payload.model_dump(exclude_unset=True)
    if "email" in changes and changes["email"] is not None:
        email = str(changes["email"]).lower()
        existing = db.scalar(select(User.id).where(User.email == email, User.id != user.id))
        if existing:
            raise AppError(409, "EMAIL_ALREADY_REGISTERED", "An account with this email already exists.")
        user.email = email
    if "display_name" in changes:
        user.display_name = changes["display_name"]
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise AppError(409, "PROFILE_UPDATE_CONFLICT", "The profile could not be updated.") from exc
    db.refresh(user)
    return success(UserRead.model_validate(user).model_dump(mode="json"))


@router.patch("/me/preferences")
def update_preferences(
    payload: PreferencesUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    preferences = db.scalar(select(UserPreferences).where(UserPreferences.user_id == user.id))
    if preferences is None:
        preferences = UserPreferences(user_id=user.id)
        db.add(preferences)
    for key, value in payload.model_dump(exclude_unset=True).items():
        if value is not None:
            setattr(preferences, key, value)
    db.commit()
    db.refresh(preferences)
    return success(
        {"theme": preferences.theme, "email_notifications": preferences.email_notifications}
    )


@router.post("/me/password")
def change_password(
    payload: PasswordChange,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_password(payload.current_password, user.password_hash):
        raise AppError(400, "CURRENT_PASSWORD_INCORRECT", "The current password is incorrect.")
    if payload.current_password == payload.new_password:
        raise AppError(422, "PASSWORD_UNCHANGED", "Choose a new password different from the current password.")
    user.password_hash = hash_password(payload.new_password)
    revoke_all_sessions(db, user.id)
    db.commit()
    return success({"message": "Password changed. Sign in again on your other devices."})


@router.delete("/me", status_code=204)
def delete_account(
    payload: PasswordConfirmation,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_password(payload.current_password, user.password_hash):
        raise AppError(400, "CURRENT_PASSWORD_INCORRECT", "The current password is incorrect.")
    from app.models.generation import Generation
    from app.models.voice_sample import VoiceSample

    storage_keys = [
        key
        for key in db.scalars(
            select(VoiceSample.storage_key).where(VoiceSample.owner_id == user.id)
        ).all()
    ]
    storage_keys.extend(
        key
        for key in db.scalars(
            select(Generation.output_storage_key).where(
                Generation.owner_id == user.id,
                Generation.output_storage_key.is_not(None),
            )
        ).all()
        if key
    )
    storage = get_storage()
    try:
        for key in storage_keys:
            storage.delete(key)
    except StorageError as exc:
        raise AppError(
            503, "ACCOUNT_AUDIO_DELETE_FAILED", "Account audio could not be securely deleted."
        ) from exc
    db.delete(user)
    db.commit()
    return None
