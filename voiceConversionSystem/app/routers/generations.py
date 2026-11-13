import logging
import uuid
from datetime import datetime, timezone

from celery.exceptions import CeleryError
from fastapi import APIRouter, Depends, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user, get_owned_generation
from app.core.config import get_settings
from app.core.errors import AppError, StorageError
from app.core.rate_limit import generation_rate_limit
from app.core.responses import success
from app.database.session import get_db
from app.models.generation import Generation
from app.models.user import User
from app.models.voice_sample import VoiceSample
from app.schemas.generation import GenerationCreate, GenerationRead
from app.services.storage import get_storage
from app.tasks.generation import process_generation

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/generations", tags=["generations"])


def generation_response(generation: Generation) -> dict:
    return GenerationRead.model_validate(
        {
            "id": generation.id,
            "voice_sample_id": generation.voice_sample_id,
            "text": generation.input_text,
            "language": generation.language,
            "status": generation.status,
            "error_code": generation.error_code,
            "error_message": generation.error_message,
            "created_at": generation.created_at,
            "started_at": generation.started_at,
            "completed_at": generation.completed_at,
            "output_mime_type": generation.output_mime_type,
            "output_size_bytes": generation.output_size_bytes,
            "output_duration_seconds": generation.output_duration_seconds,
            "audio_url": f"/api/generations/{generation.id}/audio"
            if generation.status == "completed"
            else None,
            "download_url": f"/api/downloads/generations/{generation.id}"
            if generation.status == "completed"
            else None,
        }
    ).model_dump(mode="json")


@router.post("", status_code=202, dependencies=[Depends(generation_rate_limit)])
def create_generation(
    payload: GenerationCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    voice = db.scalar(
        select(VoiceSample).where(
            VoiceSample.id == payload.voice_sample_id,
            VoiceSample.owner_id == user.id,
        )
    )
    if voice is None:
        raise AppError(404, "VOICE_NOT_FOUND", "Voice sample was not found.")
    if not voice.consent_confirmed:
        raise AppError(
            403,
            "VOICE_CONSENT_REQUIRED",
            "This voice sample is not authorized for cloning.",
        )
    generation = Generation(
        id=str(uuid.uuid4()),
        owner_id=user.id,
        voice_sample_id=voice.id,
        input_text=payload.text,
        language=payload.language or get_settings().voice_model_language,
        status="queued",
    )
    db.add(generation)
    db.commit()
    db.refresh(generation)
    try:
        process_generation.delay(generation.id)
    except Exception as exc:
        logger.exception("Could not enqueue generation %s", generation.id)
        generation.status = "failed"
        generation.error_code = "QUEUE_UNAVAILABLE"
        generation.error_message = "The audio processing queue is unavailable. Please retry later."
        generation.completed_at = datetime.now(timezone.utc)
        db.commit()
        raise AppError(
            503,
            "QUEUE_UNAVAILABLE",
            "The audio processing queue is unavailable. Please retry later.",
            data={"generation_id": generation.id, "status": "failed"},
        ) from exc
    return success(generation_response(generation))


@router.get("")
def list_generations(
    limit: int = 50,
    offset: int = 0,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    limit = min(max(limit, 1), 100)
    offset = max(offset, 0)
    generations = db.scalars(
        select(Generation)
        .where(Generation.owner_id == user.id)
        .order_by(Generation.created_at.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    total = db.scalar(
        select(func.count()).select_from(Generation).where(Generation.owner_id == user.id)
    ) or 0
    return success(
        [generation_response(item) for item in generations],
        meta={"limit": limit, "offset": offset, "total": total},
    )


@router.get("/{generation_id}")
def get_generation(
    generation_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    generation = get_owned_generation(db, generation_id, user.id)
    return success(generation_response(generation))


@router.get("/{generation_id}/audio")
def play_generation(
    generation_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return _generation_audio(generation_id, user, db, attachment=False)


@router.delete("/{generation_id}", status_code=204)
def delete_generation(
    generation_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    generation = get_owned_generation(db, generation_id, user.id)
    if generation.output_storage_key:
        try:
            get_storage().delete(generation.output_storage_key)
        except StorageError as exc:
            raise AppError(
                503, "GENERATION_DELETE_FAILED", "Generated audio could not be deleted."
            ) from exc
    db.delete(generation)
    db.commit()
    return None


def _generation_audio(generation_id: str, user: User, db: Session, *, attachment: bool):
    generation = get_owned_generation(db, generation_id, user.id)
    if generation.status != "completed" or not generation.output_storage_key:
        raise AppError(
            409,
            "GENERATION_NOT_READY",
            "Generated audio is not available until processing completes.",
            data={"status": generation.status},
        )
    try:
        contents = get_storage().read(generation.output_storage_key)
    except StorageError as exc:
        raise AppError(404, "GENERATION_AUDIO_NOT_FOUND", "Generated audio is unavailable.") from exc
    filename = f"voice-conversion-{generation.id}.wav"
    disposition = "attachment" if attachment else "inline"
    return Response(
        content=contents,
        media_type=generation.output_mime_type or "audio/wav",
        headers={
            "Content-Disposition": f'{disposition}; filename="{filename}"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
