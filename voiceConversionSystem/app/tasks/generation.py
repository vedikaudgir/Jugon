import logging
import uuid
from datetime import datetime, timezone

from celery import shared_task
from sqlalchemy import select

from app.core.config import get_settings
from app.core.errors import AppError, ModelUnavailableError, StorageError
from app.database.session import SessionLocal
from app.ml.engine import get_voice_engine
from app.ml.pipeline import generate_audio
from app.models.generation import Generation
from app.models.voice_sample import VoiceSample
from app.services.storage import get_storage

logger = logging.getLogger(__name__)


@shared_task(
    bind=True,
    name="app.tasks.generation.process_generation",
    acks_late=True,
    reject_on_worker_lost=True,
)
def process_generation(self, generation_id: str) -> None:
    del self
    db = SessionLocal()
    try:
        generation = db.scalar(
            select(Generation)
            .where(Generation.id == generation_id)
            .with_for_update()
        )
        if generation is None or generation.status != "queued":
            return
        generation.status = "processing"
        generation.started_at = datetime.now(timezone.utc)
        db.flush()
        generation_id_copy = generation.id
        voice_id = generation.voice_sample_id
        text = generation.input_text
        language = generation.language or get_settings().voice_model_language
        owner_id = generation.owner_id
        voice = db.scalar(
            select(VoiceSample).where(
                VoiceSample.id == voice_id,
                VoiceSample.owner_id == owner_id,
                VoiceSample.consent_confirmed.is_(True),
            )
        )
        if voice is None:
            raise AppError(403, "VOICE_CONSENT_REQUIRED", "The voice sample is not authorized for cloning.")
        voice_audio = get_storage().read(voice.storage_key)
        output, duration = generate_audio(
            get_voice_engine(), voice_audio, text, language=language
        )
        output_key = f"users/{owner_id}/generations/{generation_id_copy}/{uuid.uuid4()}.wav"
        storage = get_storage()
        storage.put(output_key, output, "audio/wav")
        generation = db.get(Generation, generation_id_copy)
        if generation is None:
            storage.delete(output_key)
            return
        generation.status = "completed"
        generation.output_storage_key = output_key
        generation.output_mime_type = "audio/wav"
        generation.output_size_bytes = len(output)
        generation.output_duration_seconds = duration
        generation.error_code = None
        generation.error_message = None
        generation.completed_at = datetime.now(timezone.utc)
        db.commit()
    except ModelUnavailableError:
        db.rollback()
        _mark_failed(
            db,
            generation_id,
            "MODEL_UNAVAILABLE",
            "Voice model is unavailable. Check model setup and worker logs.",
        )
        logger.warning("Generation %s failed: no voice model is configured", generation_id)
    except AppError as exc:
        db.rollback()
        _mark_failed(db, generation_id, exc.code, exc.message)
        logger.warning("Generation %s failed: %s", generation_id, exc.code)
    except StorageError:
        db.rollback()
        _mark_failed(db, generation_id, "AUDIO_STORAGE_FAILED", "Audio could not be read or saved.")
        logger.exception("Generation %s failed while accessing audio storage", generation_id)
    except Exception:
        db.rollback()
        _mark_failed(db, generation_id, "GENERATION_FAILED", "Voice generation failed unexpectedly.")
        logger.exception("Generation %s failed unexpectedly", generation_id)
    finally:
        db.close()


def _mark_failed(db, generation_id: str, code: str, message: str) -> None:
    generation = db.get(Generation, generation_id)
    if generation is None or generation.status == "completed":
        return
    generation.status = "failed"
    generation.error_code = code
    generation.error_message = message
    generation.completed_at = datetime.now(timezone.utc)
    db.commit()
