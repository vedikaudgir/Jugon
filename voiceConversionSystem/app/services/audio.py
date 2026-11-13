import json
import subprocess
import tempfile
import wave
from dataclasses import dataclass
from pathlib import Path

import soundfile

from app.core.config import get_settings
from app.core.errors import AppError


@dataclass(frozen=True)
class AudioInfo:
    extension: str
    mime_type: str
    duration_seconds: int


def _detect_audio(data: bytes) -> tuple[str, str]:
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "wav", "audio/wav"
    if data.startswith(b"\x1a\x45\xdf\xa3"):
        return "webm", "audio/webm"
    if data.startswith(b"ID3") or (
        len(data) >= 2 and data[0] == 0xFF and data[1] & 0xE0 == 0xE0
    ):
        return "mp3", "audio/mpeg"
    if len(data) >= 12 and data[4:8] == b"ftyp":
        return "m4a", "audio/mp4"
    if data.startswith(b"OggS"):
        return "ogg", "audio/ogg"
    raise AppError(
        415,
        "UNSUPPORTED_AUDIO_FORMAT",
        "The uploaded file content is not a supported WAV, MP3, M4A, OGG, or WebM audio file.",
    )


def _probe_duration(data: bytes, extension: str) -> float:
    if extension == "wav":
        try:
            with wave.open(__import__("io").BytesIO(data), "rb") as audio_file:
                if audio_file.getnchannels() < 1 or audio_file.getframerate() < 1:
                    raise ValueError("Invalid WAV stream")
                return audio_file.getnframes() / audio_file.getframerate()
        except (wave.Error, EOFError, ValueError) as exc:
            raise AppError(422, "INVALID_AUDIO", "The WAV audio stream is invalid.") from exc
    try:
        with tempfile.TemporaryDirectory() as temp_dir:
            audio_path = Path(temp_dir) / f"audio.{extension}"
            audio_path.write_bytes(data)
            result = subprocess.run(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-show_entries",
                    "format=duration:stream=codec_type",
                    "-show_streams",
                    "-of",
                    "json",
                    str(audio_path),
                ],
                capture_output=True,
                check=False,
                timeout=10,
            )
    except FileNotFoundError as exc:
        if extension != "ogg":
            raise AppError(
                503, "AUDIO_PROBE_UNAVAILABLE", "Audio validation requires ffprobe to be installed."
            ) from exc
        try:
            with tempfile.TemporaryDirectory() as temp_dir:
                audio_path = Path(temp_dir) / "audio.ogg"
                audio_path.write_bytes(data)
                with soundfile.SoundFile(audio_path) as decoded:
                    if decoded.channels < 1 or decoded.samplerate < 1:
                        raise ValueError("Invalid OGG stream")
                    decoded.read(dtype="float32", always_2d=True)
                    return len(decoded) / decoded.samplerate
        except (RuntimeError, ValueError, soundfile.LibsndfileError) as decode_error:
            raise AppError(422, "INVALID_AUDIO", "The uploaded OGG audio stream is invalid.") from decode_error
    except subprocess.TimeoutExpired as exc:
        raise AppError(422, "INVALID_AUDIO", "Audio validation timed out.") from exc
    if result.returncode != 0:
        raise AppError(422, "INVALID_AUDIO", "The uploaded audio stream could not be decoded.")
    try:
        probe = json.loads(result.stdout)
        if not any(stream.get("codec_type") == "audio" for stream in probe.get("streams", [])):
            raise ValueError("No audio stream was found")
        duration = float(probe["format"]["duration"])
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise AppError(422, "INVALID_AUDIO", "The audio duration could not be determined.") from exc
    return duration


def validate_audio(data: bytes, *, max_bytes: int | None = None) -> AudioInfo:
    settings = get_settings()
    limit = max_bytes or settings.upload_max_bytes
    if not data:
        raise AppError(422, "EMPTY_AUDIO", "The uploaded audio file is empty.")
    if len(data) > limit:
        raise AppError(413, "UPLOAD_TOO_LARGE", f"Audio uploads must be {limit // (1024 * 1024)} MB or smaller.")
    extension, mime_type = _detect_audio(data)
    duration = _probe_duration(data, extension)
    if duration <= 0:
        raise AppError(422, "INVALID_AUDIO", "The audio must contain at least one frame.")
    if duration > settings.upload_max_duration_seconds:
        raise AppError(
            422,
            "AUDIO_TOO_LONG",
            f"Audio must be {settings.upload_max_duration_seconds} seconds or shorter.",
        )
    return AudioInfo(extension, mime_type, max(1, round(duration)))


def preprocess_to_pcm16k(input_path: Path) -> Path:
    output = input_path.with_name(f"{input_path.stem}-pcm16k.wav")
    try:
        result = subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-y",
                "-i",
                str(input_path),
                "-vn",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-c:a",
                "pcm_s16le",
                str(output),
            ],
            capture_output=True,
            check=False,
            timeout=60,
        )
    except FileNotFoundError as exc:
        raise AppError(503, "AUDIO_PROCESSOR_UNAVAILABLE", "Audio processing requires ffmpeg.") from exc
    except subprocess.TimeoutExpired as exc:
        raise AppError(422, "AUDIO_PROCESSING_TIMEOUT", "Audio preprocessing timed out.") from exc
    if result.returncode != 0 or not output.is_file() or output.stat().st_size == 0:
        raise AppError(422, "AUDIO_PREPROCESSING_FAILED", "The voice sample could not be preprocessed.")
    return output
