import io

import numpy as np
import soundfile

from app.core.errors import AppError

OUTPUT_SAMPLE_RATE = 24000
_PEAK_TARGET = 0.89125094
_MIN_OUTPUT_SECONDS = 0.1


def postprocess_generated_audio(audio: bytes) -> bytes:
    """Validate XTTS output, trim low-level leading/trailing silence, and encode WAV."""
    try:
        waveform, sample_rate = soundfile.read(
            io.BytesIO(audio), dtype="float32", always_2d=True
        )
    except (RuntimeError, soundfile.LibsndfileError) as exc:
        raise AppError(500, "MODEL_OUTPUT_INVALID", "The model returned invalid audio.") from exc
    if (
        sample_rate != OUTPUT_SAMPLE_RATE
        or waveform.shape[1] != 1
        or waveform.shape[0] == 0
        or not np.isfinite(waveform).all()
    ):
        raise AppError(
            500, "MODEL_OUTPUT_INVALID", "The model returned empty or unsupported audio."
        )

    mono = waveform[:, 0]
    peak = float(np.max(np.abs(mono)))
    if peak < 0.0001:
        raise AppError(500, "MODEL_OUTPUT_INVALID", "The model returned silent audio.")
    active = np.flatnonzero(np.abs(mono) >= max(0.0001, peak * 0.005))
    if active.size == 0:
        raise AppError(500, "MODEL_OUTPUT_INVALID", "The model returned silent audio.")
    margin = int(0.08 * sample_rate)
    mono = mono[max(0, int(active[0]) - margin) : min(mono.size, int(active[-1]) + margin + 1)]
    if mono.size < _MIN_OUTPUT_SECONDS * sample_rate:
        raise AppError(500, "MODEL_OUTPUT_INVALID", "The model returned an implausibly short audio clip.")
    mono = mono * (_PEAK_TARGET / float(np.max(np.abs(mono))))

    output = io.BytesIO()
    soundfile.write(output, mono, sample_rate, format="WAV", subtype="PCM_16")
    encoded = output.getvalue()
    if len(encoded) <= 44:
        raise AppError(500, "MODEL_OUTPUT_INVALID", "The model returned an empty audio file.")
    return encoded
