import tempfile
from pathlib import Path

from app.ml.audio_postprocessing import postprocess_generated_audio
from app.ml.audio_preprocessing import preprocess_reference_audio
from app.core.config import get_settings
from app.core.errors import AppError
from app.ml.engine import VoiceEngine
from app.services.audio import validate_audio


def generate_audio(
    engine: VoiceEngine,
    voice_audio: bytes,
    text: str,
    *,
    language: str | None = None,
) -> tuple[bytes, int]:
    if not text.strip():
        raise AppError(422, "INVALID_TEXT", "Text cannot be blank.")
    info = validate_audio(voice_audio)
    max_reference_duration = get_settings().voice_reference_max_duration_seconds
    if info.duration_seconds > max_reference_duration:
        raise AppError(
            422,
            "REFERENCE_AUDIO_TOO_LONG",
            f"Reference audio must be {max_reference_duration} seconds or shorter.",
        )
    with tempfile.TemporaryDirectory(prefix="voiceforge-") as directory:
        source = Path(directory) / f"voice-sample.{info.extension}"
        source.write_bytes(voice_audio)
        canonical = preprocess_reference_audio(source, Path(directory) / "reference-16khz.wav")
        generated = engine.generate(canonical, text.strip(), language=language)
    output = postprocess_generated_audio(generated)
    info = validate_audio(output)
    if info.extension != "wav":
        raise AppError(500, "MODEL_OUTPUT_INVALID", "The model must return valid WAV audio.")
    return output, info.duration_seconds
