#!/usr/bin/env python
"""Download/cache XTTS-v2 weights after the operator enables the model license."""

from app.core.config import get_settings
from app.ml.license import coqui_noncommercial_license


def main() -> None:
    settings = get_settings()
    if not settings.voice_model_license_accepted:
        raise SystemExit(
            "Review XTTS-v2's CPML and set VOICE_MODEL_LICENSE_ACCEPTED=true "
            "for permitted non-commercial use before downloading weights."
        )
    from TTS.api import TTS

    with coqui_noncommercial_license(settings.voice_model_license_accepted):
        TTS(
            model_name=settings.voice_model_name,
            progress_bar=True,
            gpu=False,
        )
    print(f"Cached pretrained model: {settings.voice_model_name}")


if __name__ == "__main__":
    main()
