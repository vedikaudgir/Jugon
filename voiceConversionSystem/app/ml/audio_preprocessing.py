import subprocess
from pathlib import Path

import numpy as np
import soundfile
from scipy.signal import resample_poly

from app.core.config import get_settings
from app.core.errors import AppError

REFERENCE_SAMPLE_RATE = 16000
_MIN_REFERENCE_SECONDS = 1.0
_MIN_RMS = 0.0001


def preprocess_reference_audio(input_path: Path, output_path: Path) -> Path:
    """Decode, trim silence, resample, mono-mix, and normalize a reference recording."""
    settings = get_settings()
    command = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-y",
        "-i",
        str(input_path),
        "-vn",
        "-af",
        (
            "silenceremove=start_periods=1:start_duration=0.1:"
            "start_threshold=-50dB:start_silence=0.1:stop_periods=1:"
            "stop_duration=0.3:stop_threshold=-50dB:stop_silence=0.3"
        ),
        "-ac",
        "1",
        "-ar",
        str(REFERENCE_SAMPLE_RATE),
        "-c:a",
        "pcm_f32le",
        str(output_path),
    ]
    result = None
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            check=False,
            timeout=90,
        )
    except FileNotFoundError as exc:
        if input_path.suffix.lower() != ".ogg":
            raise AppError(
                503, "AUDIO_PROCESSOR_UNAVAILABLE", "Audio preprocessing requires ffmpeg."
            ) from exc
        _preprocess_ogg_without_ffmpeg(input_path, output_path)
    except subprocess.TimeoutExpired as exc:
        raise AppError(422, "AUDIO_PROCESSING_TIMEOUT", "Audio preprocessing timed out.") from exc
    if result is not None and result.returncode != 0:
        raise AppError(
            422, "AUDIO_PREPROCESSING_FAILED", "The voice sample could not be preprocessed."
        )
    if not output_path.is_file() or output_path.stat().st_size == 0:
        raise AppError(
            422, "AUDIO_PREPROCESSING_FAILED", "The voice sample could not be preprocessed."
        )

    try:
        waveform, sample_rate = soundfile.read(
            output_path, dtype="float32", always_2d=True
        )
    except (RuntimeError, soundfile.LibsndfileError) as exc:
        raise AppError(422, "INVALID_AUDIO", "The voice sample could not be decoded.") from exc
    if sample_rate != REFERENCE_SAMPLE_RATE or waveform.shape[1] != 1:
        raise AppError(422, "AUDIO_PREPROCESSING_FAILED", "Audio conversion produced an invalid format.")
    mono = waveform[:, 0]
    duration = mono.size / sample_rate
    if not np.isfinite(mono).all() or duration < _MIN_REFERENCE_SECONDS:
        raise AppError(
            422,
            "REFERENCE_AUDIO_TOO_SHORT",
            "Reference audio must contain at least one second of usable speech.",
        )
    if duration > settings.voice_reference_max_duration_seconds:
        raise AppError(
            422,
            "REFERENCE_AUDIO_TOO_LONG",
            f"Reference audio must be {settings.voice_reference_max_duration_seconds} seconds or shorter.",
        )
    peak = float(np.max(np.abs(mono)))
    rms = float(np.sqrt(np.mean(np.square(mono), dtype=np.float64)))
    if peak < _MIN_RMS or rms < _MIN_RMS:
        raise AppError(
            422, "REFERENCE_AUDIO_SILENT", "The reference recording contains no usable speech."
        )
    normalized = mono * (0.89125094 / peak)
    soundfile.write(output_path, normalized, sample_rate, subtype="PCM_16")
    return output_path


def _preprocess_ogg_without_ffmpeg(input_path: Path, output_path: Path) -> None:
    try:
        waveform, sample_rate = soundfile.read(
            input_path, dtype="float32", always_2d=True
        )
    except (RuntimeError, soundfile.LibsndfileError) as exc:
        raise AppError(422, "INVALID_AUDIO", "The OGG reference could not be decoded.") from exc
    if sample_rate < 1 or waveform.shape[0] == 0 or not np.isfinite(waveform).all():
        raise AppError(422, "INVALID_AUDIO", "The OGG reference contains invalid samples.")

    mono = waveform.mean(axis=1)
    peak = float(np.max(np.abs(mono)))
    if peak == 0:
        raise AppError(
            422, "REFERENCE_AUDIO_SILENT", "The reference recording contains no usable speech."
        )
    active = np.flatnonzero(np.abs(mono) >= max(0.0031623, peak * 0.01))
    if active.size:
        start = max(0, int(active[0]) - int(0.1 * sample_rate))
        end = min(mono.size, int(active[-1]) + int(0.3 * sample_rate) + 1)
        mono = mono[start:end]

    divisor = int(np.gcd(sample_rate, REFERENCE_SAMPLE_RATE))
    mono = resample_poly(
        mono,
        REFERENCE_SAMPLE_RATE // divisor,
        sample_rate // divisor,
    ).astype(np.float32)
    soundfile.write(output_path, mono, REFERENCE_SAMPLE_RATE, subtype="PCM_16")
