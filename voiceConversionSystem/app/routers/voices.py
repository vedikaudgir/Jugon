import logging
import re
import uuid
from datetime import datetime, timezone
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user, get_owned_voice
from app.core.config import get_settings
from app.core.errors import AppError, StorageError
from app.core.rate_limit import upload_rate_limit
from app.core.responses import success
from app.database.session import get_db
from app.models.user import User
from app.models.voice_sample import VoiceSample
from app.schemas.voice import VoiceRename, VoiceSampleRead
from app.services.audio import validate_audio
from app.services.storage import get_storage

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/voices", tags=["voice samples"])
_SAFE_NAME = re.compile(r"[^a-zA-Z0-9._ -]+")


def voice_response(voice: VoiceSample) -> dict:
    return VoiceSampleRead.model_validate(
        {
            "id": voice.id,
            "name": voice.name,
            "mime_type": voice.mime_type,
            "format": voice.format,
            "size_bytes": voice.size_bytes,
            "duration_seconds": voice.duration_seconds,
            "consent_confirmed": voice.consent_confirmed,
            "consent_confirmed_at": voice.consent_confirmed_at,
            "created_at": voice.created_at,
            "preview_url": f"/api/voices/{voice.id}/audio",
        }
    ).model_dump(mode="json")


@router.post("", status_code=201, dependencies=[Depends(upload_rate_limit)])
async def upload_voice(
    file: UploadFile = File(...),
    consent_confirmed: bool = Form(...),
    name: str | None = Form(default=None, max_length=160),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    settings = get_settings()
    if not consent_confirmed:
        raise AppError(
            403,
            "VOICE_CONSENT_REQUIRED",
            "Confirm that you own or have explicit permission to use this voice sample.",
        )
    contents = await file.read(settings.upload_max_bytes + 1)
    if len(contents) > settings.upload_max_bytes:
        raise AppError(
            413,
            "UPLOAD_TOO_LARGE",
            f"Audio uploads must be {settings.upload_max_bytes // (1024 * 1024)} MB or smaller.",
        )
    audio = validate_audio(contents)
    safe_name = _SAFE_NAME.sub("", (name or file.filename or "Voice sample").strip()).strip(" .")
    safe_name = safe_name[:160] or "Voice sample"
    voice_id = str(uuid.uuid4())
    storage_key = f"users/{user.id}/voices/{voice_id}.{audio.extension}"
    storage = get_storage()
    storage.put(storage_key, contents, audio.mime_type)
    voice = VoiceSample(
        id=voice_id,
        owner_id=user.id,
        name=safe_name,
        storage_key=storage_key,
        mime_type=audio.mime_type,
        format=audio.extension,
        size_bytes=len(contents),
        duration_seconds=audio.duration_seconds,
        consent_confirmed=True,
        consent_statement="User attested to owning or having permission to use this voice.",
        consent_confirmed_at=datetime.now(timezone.utc),
    )
    db.add(voice)
    try:
        db.commit()
        db.refresh(voice)
    except Exception:
        db.rollback()
        try:
            storage.delete(storage_key)
        except StorageError:
            logger.exception("Could not remove unreferenced upload after database failure")
        raise
    return success(voice_response(voice))


@router.get("")
def list_voices(
    limit: int = 50,
    offset: int = 0,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    limit = min(max(limit, 1), 100)
    offset = max(offset, 0)
    base = select(VoiceSample).where(VoiceSample.owner_id == user.id)
    voices = db.scalars(
        base.order_by(VoiceSample.created_at.desc()).limit(limit).offset(offset)
    ).all()
    total = db.scalar(
        select(func.count()).select_from(VoiceSample).where(VoiceSample.owner_id == user.id)
    ) or 0
    return success(
        [voice_response(voice) for voice in voices],
        meta={"limit": limit, "offset": offset, "total": total},
    )


@router.get("/{voice_id}")
def get_voice(
    voice_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    voice = get_owned_voice(db, voice_id, user.id)
    return success(voice_response(voice))


@router.get("/{voice_id}/audio")
def preview_voice(
    voice_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    voice = get_owned_voice(db, voice_id, user.id)
    try:
        contents = get_storage().read(voice.storage_key)
    except StorageError as exc:
        raise AppError(404, "VOICE_AUDIO_NOT_FOUND", "Voice sample audio is unavailable.") from exc
    filename = quote(f"voice-sample.{voice.format}")
    return Response(
        content=contents,
        media_type=voice.mime_type,
        headers={
            "Content-Disposition": f'inline; filename="{filename}"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.patch("/{voice_id}")
def rename_voice(
    voice_id: str,
    payload: VoiceRename,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    voice = get_owned_voice(db, voice_id, user.id)
    name = _SAFE_NAME.sub("", payload.name.strip()).strip(" .")
    if not name:
        raise AppError(422, "INVALID_VOICE_NAME", "Enter a valid voice sample name.")
    voice.name = name[:160]
    db.commit()
    db.refresh(voice)
    return success(voice_response(voice))


@router.delete("/{voice_id}", status_code=204)
def delete_voice(
    voice_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    voice = get_owned_voice(db, voice_id, user.id)
    try:
        get_storage().delete(voice.storage_key)
    except StorageError as exc:
        raise AppError(503, "VOICE_DELETE_FAILED", "The voice sample could not be deleted.") from exc
    db.delete(voice)
    db.commit()
    return None
