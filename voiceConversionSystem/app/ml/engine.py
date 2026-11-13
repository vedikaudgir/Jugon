import logging
import tempfile
import threading
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from app.core.config import get_settings
from app.core.errors import ModelUnavailableError
from app.ml.inference import synthesize_with_xtts_api
from app.ml.languages import SUPPORTED_XTTS_LANGUAGES
from app.ml.license import coqui_noncommercial_license
from app.ml.speaker_conditioning import prepare_xtts_reference

logger = logging.getLogger(__name__)


class VoiceEngine(ABC):
    @abstractmethod
    def generate(
        self, canonical_audio: Path, text: str, language: str | None = None
    ) -> bytes:
        """Return generated WAV bytes, or raise without fabricating output."""


class UnavailableVoiceEngine(VoiceEngine):
    def generate(
        self, canonical_audio: Path, text: str, language: str | None = None
    ) -> bytes:
        del canonical_audio, text, language
        raise ModelUnavailableError(
            "XTTS-v2 is disabled. Review its non-commercial license and set "
            "VOICE_MODEL_LICENSE_ACCEPTED=true to enable inference."
        )


class XTTSVoiceEngine(VoiceEngine):
    """Lazy-loaded, serialized adapter for the pretrained XTTS-v2 model."""

    def __init__(
        self,
        *,
        model_name: str,
        model_path: str | None,
        language: str,
        device_setting: str = "auto",
        cpu_threads: int = 4,
    ) -> None:
        self.model_name = model_name
        self.model_path = Path(model_path) if model_path else None
        self.language = language
        self.device_setting = device_setting
        self.cpu_threads = cpu_threads
        self._model: Any | None = None
        self._load_lock = threading.Lock()
        self._inference_lock = threading.Lock()

    def _load(self) -> None:
        if self._model is not None:
            return
        with self._load_lock:
            if self._model is not None:
                return
            try:
                import torch
                from TTS.api import TTS

                if self.device_setting == "auto":
                    device = "cuda" if torch.cuda.is_available() else "cpu"
                elif self.device_setting.startswith("cuda") and not torch.cuda.is_available():
                    logger.warning("CUDA was requested but is unavailable; using CPU inference.")
                    device = "cpu"
                else:
                    device = self.device_setting
                if device == "cpu":
                    torch.set_num_threads(max(1, self.cpu_threads))

                with coqui_noncommercial_license(
                    get_settings().voice_model_license_accepted
                ):
                    if self.model_path:
                        model_file = self.model_path / "model.pth"
                        config_file = self.model_path / "config.json"
                        if not model_file.is_file() or not config_file.is_file():
                            raise ModelUnavailableError(
                                "VOICE_MODEL_PATH must contain XTTS model.pth and config.json files."
                            )
                        model = TTS(
                            model_path=str(model_file),
                            config_path=str(config_file),
                            progress_bar=False,
                            gpu=device == "cuda",
                        )
                    else:
                        model = TTS(
                            model_name=self.model_name,
                            progress_bar=False,
                            gpu=device == "cuda",
                        )
                if not hasattr(model.synthesizer.tts_model, "get_conditioning_latents"):
                    raise ModelUnavailableError(
                        "The configured model does not expose XTTS speaker conditioning."
                    )
                self._model = model
                logger.info("Loaded %s on %s", self.model_name, device)
            except ModelUnavailableError:
                raise
            except ImportError as exc:
                logger.exception("Coqui TTS is not installed")
                raise ModelUnavailableError(
                    "XTTS inference dependencies are missing; install requirements-ml.txt."
                ) from exc
            except Exception as exc:
                logger.exception("Could not load XTTS-v2")
                raise ModelUnavailableError(
                    "XTTS-v2 could not be loaded. Check model access, cache, and available memory."
                ) from exc

    def generate(
        self, canonical_audio: Path, text: str, language: str | None = None
    ) -> bytes:
        settings = get_settings()
        if not settings.voice_model_license_accepted:
            raise ModelUnavailableError(
                "XTTS-v2 inference requires explicit acceptance of its non-commercial model license."
            )
        if not text.strip() or len(text) > settings.generation_text_max_length:
            raise ValueError(
                f"Text must contain 1 to {settings.generation_text_max_length} non-whitespace characters."
            )
        selected_language = (language or self.language).lower()
        if selected_language not in SUPPORTED_XTTS_LANGUAGES:
            raise ValueError(f"XTTS-v2 does not support language {selected_language!r}.")
        self._load()
        import torch

        try:
            speaker = prepare_xtts_reference(canonical_audio)
            with tempfile.TemporaryDirectory(prefix="voiceforge-xtts-") as directory:
                output_path = Path(directory) / "generated.wav"
                with self._inference_lock, torch.inference_mode():
                    synthesize_with_xtts_api(
                        self._model,
                        speaker_wav=speaker.speaker_wav,
                        text=text.strip(),
                        language=selected_language,
                        output_path=output_path,
                    )
                if not output_path.is_file() or output_path.stat().st_size <= 44:
                    raise ValueError("XTTS returned an empty or invalid WAV file.")
                return output_path.read_bytes()
        except ModelUnavailableError:
            raise
        except Exception as exc:
            if torch.cuda.is_available() and isinstance(exc, torch.cuda.OutOfMemoryError):
                torch.cuda.empty_cache()
                logger.exception("XTTS ran out of GPU memory")
                raise RuntimeError(
                    "XTTS ran out of GPU memory. Retry with VOICE_MODEL_DEVICE=cpu or a GPU with more memory."
                ) from exc
            logger.exception("XTTS voice inference failed")
            raise RuntimeError("XTTS failed during voice-conditioned inference.") from exc


_engine: VoiceEngine | None = None
_engine_lock = threading.Lock()


def get_voice_engine() -> VoiceEngine:
    global _engine
    if _engine is None:
        with _engine_lock:
            if _engine is None:
                settings = get_settings()
                _engine = (
                    XTTSVoiceEngine(
                        model_name=settings.voice_model_name,
                        model_path=settings.voice_model_path,
                        language=settings.voice_model_language,
                        device_setting=settings.voice_model_device,
                        cpu_threads=settings.voice_model_cpu_threads,
                    )
                    if settings.voice_model_license_accepted
                    else UnavailableVoiceEngine()
                )
    return _engine


def model_is_configured() -> bool:
    import importlib.util

    settings = get_settings()
    if not settings.voice_model_license_accepted or importlib.util.find_spec("TTS") is None:
        return False
    if settings.voice_model_path:
        model_path = Path(settings.voice_model_path)
        return (model_path / "model.pth").is_file() and (model_path / "config.json").is_file()
    return True
