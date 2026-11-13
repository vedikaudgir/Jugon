#!/usr/bin/env python
"""Generate a speaker-conditioned WAV from an authorized reference recording."""

import argparse
import json
from pathlib import Path

import soundfile

from app.core.config import get_settings
from app.ml.engine import get_voice_engine
from app.ml.languages import SUPPORTED_XTTS_LANGUAGES
from app.ml.pipeline import generate_audio


def main() -> None:
    settings = get_settings()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", required=True, type=Path, help="Reference speaker audio")
    parser.add_argument("--text", required=True, help="Text to speak")
    parser.add_argument("--output", required=True, type=Path, help="Destination WAV path")
    parser.add_argument(
        "--language",
        choices=sorted(SUPPORTED_XTTS_LANGUAGES),
        default=settings.voice_model_language,
    )
    args = parser.parse_args()
    if not args.reference.is_file():
        parser.error("--reference must be an existing supported audio file")

    audio, duration = generate_audio(
        get_voice_engine(),
        args.reference.read_bytes(),
        args.text,
        language=args.language,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(audio)
    details = soundfile.info(args.output)
    if (
        details.frames == 0
        or details.samplerate != 24000
        or details.channels != 1
        or details.format != "WAV"
    ):
        args.output.unlink(missing_ok=True)
        raise RuntimeError("Generated output failed WAV playback validation.")
    print(
        json.dumps(
            {
                "output": str(args.output.resolve()),
                "format": details.format,
                "sample_rate": details.samplerate,
                "channels": details.channels,
                "duration_seconds": duration,
                "size_bytes": args.output.stat().st_size,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
