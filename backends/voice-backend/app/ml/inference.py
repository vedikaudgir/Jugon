import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

import numpy as np
import soundfile


def synthesize_with_xtts_api(
    tts: Any,
    *,
    speaker_wav: Path,
    text: str,
    language: str,
    output_path: Path,
) -> None:
    """Run XTTS through Coqui's public Python API using the user's reference WAV."""
    with _windows_torchaudio_load_compat():
        tts.tts_to_file(
            text=text,
            speaker_wav=str(speaker_wav),
            language=language,
            file_path=str(output_path),
            split_sentences=True,
        )


@contextmanager
def _windows_torchaudio_load_compat() -> Iterator[None]:
    if sys.platform != "win32":
        yield
        return

    import torch
    import torchaudio

    original_load = torchaudio.load

    def load(uri: str | Path, *args: Any, **kwargs: Any) -> Any:
        if Path(uri).suffix.lower() == ".wav" and not args and not kwargs:
            waveform, sample_rate = soundfile.read(
                uri, dtype="float32", always_2d=True
            )
            return torch.from_numpy(np.ascontiguousarray(waveform.T)), sample_rate
        return original_load(uri, *args, **kwargs)

    torchaudio.load = load
    try:
        yield
    finally:
        torchaudio.load = original_load
