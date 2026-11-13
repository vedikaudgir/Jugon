from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class XTTSReference:
    speaker_wav: Path


def prepare_xtts_reference(reference_audio: Path) -> XTTSReference:
    """Validate the preprocessed user recording passed to XTTS's speaker_wav API."""
    if not reference_audio.is_file() or reference_audio.stat().st_size == 0:
        raise ValueError("The preprocessed reference recording is missing or empty.")
    return XTTSReference(speaker_wav=reference_audio)
