import io
import os
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import soundfile

from app.core.errors import AppError, ModelUnavailableError
from app.ml import engine as engine_module
from app.ml.audio_postprocessing import postprocess_generated_audio
from app.ml.audio_preprocessing import preprocess_reference_audio
from app.ml.engine import XTTSVoiceEngine
from app.ml.inference import _windows_torchaudio_load_compat
from app.ml.pipeline import generate_audio
from app.ml.speaker_conditioning import prepare_xtts_reference
from app.services.audio import validate_audio


def wav_bytes(sample_rate: int, samples: np.ndarray) -> bytes:
    output = io.BytesIO()
    soundfile.write(output, samples, sample_rate, format="WAV", subtype="PCM_16")
    return output.getvalue()


def test_audio_validation_rejects_unsupported_and_corrupt_audio():
    with pytest.raises(AppError) as unsupported:
        validate_audio(b"not an audio stream")
    assert unsupported.value.code == "UNSUPPORTED_AUDIO_FORMAT"

    corrupt = b"RIFF" + b"\x00" * 4 + b"WAVE" + b"\x00" * 8
    with pytest.raises(AppError) as invalid:
        validate_audio(corrupt)
    assert invalid.value.code == "INVALID_AUDIO"


def test_reference_preprocessing_converts_trims_and_normalizes(tmp_path, monkeypatch):
    source = tmp_path / "source.wav"
    source.write_bytes(b"placeholder")
    output = tmp_path / "reference.wav"
    source_audio = np.concatenate(
        (
            np.zeros(4000, dtype=np.float32),
            np.sin(np.arange(24000, dtype=np.float32) * 0.02) * 0.1,
            np.zeros(8000, dtype=np.float32),
        )
    )
    def fake_ffmpeg(command, **_kwargs):
        assert "-ac" in command and command[command.index("-ac") + 1] == "1"
        assert command[command.index("-ar") + 1] == "16000"
        assert "silenceremove" in command[command.index("-af") + 1]
        soundfile.write(output, source_audio[4000:-8000], 16000, subtype="PCM_16")
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr("app.ml.audio_preprocessing.subprocess.run", fake_ffmpeg)
    result = preprocess_reference_audio(source, output)
    audio, sample_rate = soundfile.read(result, dtype="float32", always_2d=True)
    assert sample_rate == 16000
    assert audio.shape[1] == 1
    assert audio.shape[0] < source_audio.shape[0]
    assert np.max(np.abs(audio)) == pytest.approx(0.891, abs=0.01)


def test_reference_preprocessing_rejects_silence(tmp_path, monkeypatch):
    source = tmp_path / "source.wav"
    source.write_bytes(b"placeholder")
    output = tmp_path / "reference.wav"

    def fake_ffmpeg(_command, **_kwargs):
        soundfile.write(output, np.zeros(24000, dtype=np.float32), 16000)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr("app.ml.audio_preprocessing.subprocess.run", fake_ffmpeg)
    with pytest.raises(AppError) as error:
        preprocess_reference_audio(source, output)
    assert error.value.code == "REFERENCE_AUDIO_SILENT"


def test_ogg_validation_and_preprocessing_without_ffmpeg(tmp_path, monkeypatch):
    source = tmp_path / "source.ogg"
    sample_rate = 22050
    samples = np.concatenate(
        (
            np.zeros(sample_rate, dtype=np.float32),
            np.sin(np.arange(sample_rate * 2, dtype=np.float32) * 0.02) * 0.1,
            np.zeros(sample_rate, dtype=np.float32),
        )
    )
    soundfile.write(source, samples, sample_rate, format="OGG", subtype="VORBIS")
    audio_info = validate_audio(source.read_bytes())
    assert audio_info.extension == "ogg"
    assert audio_info.duration_seconds == 4

    def ffmpeg_unavailable(*_args, **_kwargs):
        raise FileNotFoundError("ffmpeg is not installed")

    monkeypatch.setattr("app.ml.audio_preprocessing.subprocess.run", ffmpeg_unavailable)
    output = preprocess_reference_audio(source, tmp_path / "reference.wav")
    waveform, output_rate = soundfile.read(output, dtype="float32", always_2d=True)
    assert output_rate == 16000
    assert waveform.shape[1] == 1
    assert 2.0 < waveform.shape[0] / output_rate < 3.0
    assert np.max(np.abs(waveform)) == pytest.approx(0.891, abs=0.01)


def test_output_postprocessing_trims_normalizes_and_rejects_invalid_audio():
    signal = np.sin(np.arange(24000, dtype=np.float32) * 0.03) * 0.2
    original = np.concatenate((np.zeros(3000, dtype=np.float32), signal, np.zeros(3000, dtype=np.float32)))
    output = postprocess_generated_audio(wav_bytes(24000, original))
    decoded, sample_rate = soundfile.read(io.BytesIO(output), dtype="float32")
    assert sample_rate == 24000
    assert decoded.size < original.size
    assert np.max(np.abs(decoded)) == pytest.approx(0.891, abs=0.01)

    with pytest.raises(AppError, match="unsupported audio"):
        postprocess_generated_audio(wav_bytes(16000, signal))
    with pytest.raises(AppError, match="silent audio"):
        postprocess_generated_audio(wav_bytes(24000, np.zeros(24000, dtype=np.float32)))
    with pytest.raises(AppError, match="invalid audio"):
        postprocess_generated_audio(b"broken")


def test_xtts_conditioning_uses_preprocessed_reference(tmp_path):
    reference = tmp_path / "reference.wav"
    reference.write_bytes(b"reference")
    conditioning = prepare_xtts_reference(reference)
    assert conditioning.speaker_wav == reference


def test_windows_torchaudio_reference_loading_uses_soundfile(tmp_path, monkeypatch):
    reference = tmp_path / "reference.wav"
    soundfile.write(reference, np.array([0.25, -0.5], dtype=np.float32), 16000)
    loaded = []
    torchaudio = types.ModuleType("torchaudio")
    original_load = lambda *_args, **_kwargs: "original loader"
    torchaudio.load = original_load
    torch = types.ModuleType("torch")
    torch.from_numpy = lambda array: array
    monkeypatch.setitem(sys.modules, "torchaudio", torchaudio)
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setattr("app.ml.inference.sys.platform", "win32")

    with _windows_torchaudio_load_compat():
        waveform, sample_rate = torchaudio.load(reference)
        loaded.append((waveform, sample_rate))
    assert loaded[0][1] == 16000
    assert loaded[0][0].shape == (1, 2)
    assert loaded[0][0][0].tolist() == pytest.approx([0.25, -0.5])
    assert torchaudio.load(reference) == "original loader"


def test_model_loads_once_and_generates_conditioned_audio(tmp_path, monkeypatch):
    settings = SimpleNamespace(
        voice_model_license_accepted=True,
        generation_text_max_length=1000,
    )
    monkeypatch.setattr(engine_module, "get_settings", lambda: settings)
    monkeypatch.setenv("COQUI_TOS_AGREED", "0")
    load_count = 0

    class XTTSModel:
        def get_conditioning_latents(self, *, audio_path):
            assert len(audio_path) == 1
            return object(), object()

    class FakeTTS:
        def __init__(self, **_kwargs):
            nonlocal load_count
            assert os.environ["COQUI_TOS_AGREED"] == "1"
            load_count += 1
            self.synthesizer = SimpleNamespace(tts_model=XTTSModel())

        def tts_to_file(
            self, *, text, speaker_wav, language, file_path, split_sentences
        ):
            assert text == "Hello there."
            assert Path(speaker_wav) == reference
            assert language == "fr"
            assert split_sentences is True
            soundfile.write(
                file_path, np.ones(1200, dtype=np.float32) * 0.2, 24000
            )

    reference = tmp_path / "reference.wav"
    reference.write_bytes(b"reference")
    tts_package = types.ModuleType("TTS")
    tts_api = types.ModuleType("TTS.api")
    tts_api.TTS = FakeTTS
    monkeypatch.setitem(sys.modules, "TTS", tts_package)
    monkeypatch.setitem(sys.modules, "TTS.api", tts_api)

    engine = XTTSVoiceEngine(
        model_name="tts_models/multilingual/multi-dataset/xtts_v2",
        model_path=None,
        language="en",
    )
    generated = engine.generate(reference, "Hello there.", language="fr")
    engine.generate(reference, "Hello there.", language="fr")
    waveform, sample_rate = soundfile.read(io.BytesIO(generated), dtype="float32")
    assert sample_rate == 24000
    assert waveform.size > 0
    assert load_count == 1
    assert os.environ["COQUI_TOS_AGREED"] == "0"


def test_model_requires_license_and_surfaces_inference_errors(tmp_path, monkeypatch):
    monkeypatch.setattr(
        engine_module,
        "get_settings",
        lambda: SimpleNamespace(
            voice_model_license_accepted=False,
            generation_text_max_length=1000,
        ),
    )
    engine = XTTSVoiceEngine(
        model_name="xtts", model_path=None, language="en"
    )
    with pytest.raises(ModelUnavailableError, match="explicit acceptance"):
        engine.generate(tmp_path / "reference.wav", "hello")

    monkeypatch.setattr(
        engine_module,
        "get_settings",
        lambda: SimpleNamespace(
            voice_model_license_accepted=True,
            generation_text_max_length=1000,
        ),
    )
    with pytest.raises(ValueError, match="non-whitespace"):
        engine.generate(tmp_path / "reference.wav", " \n ")


def test_model_inference_failure_is_explicit(tmp_path, monkeypatch):
    monkeypatch.setattr(
        engine_module,
        "get_settings",
        lambda: SimpleNamespace(
            voice_model_license_accepted=True,
            generation_text_max_length=1000,
        ),
    )

    class FailingModel:
        def get_conditioning_latents(self, *, audio_path):
            return object(), object()

    class FakeTTS:
        def __init__(self, **_kwargs):
            self.synthesizer = SimpleNamespace(tts_model=FailingModel())

        def tts_to_file(self, **_kwargs):
            raise RuntimeError("model failure")

    tts_package = types.ModuleType("TTS")
    tts_api = types.ModuleType("TTS.api")
    tts_api.TTS = FakeTTS
    monkeypatch.setitem(sys.modules, "TTS", tts_package)
    monkeypatch.setitem(sys.modules, "TTS.api", tts_api)

    engine = XTTSVoiceEngine(model_name="xtts", model_path=None, language="en")
    reference = tmp_path / "reference.wav"
    reference.write_bytes(b"reference")
    with pytest.raises(RuntimeError, match="voice-conditioned inference"):
        engine.generate(reference, "Hello.")


class FakeEngine:
    def __init__(self, output: bytes):
        self.output = output

    def generate(
        self, canonical_audio: Path, text: str, language: str | None = None
    ) -> bytes:
        audio, sample_rate = soundfile.read(canonical_audio, dtype="float32")
        assert sample_rate == 16000
        assert audio.size >= sample_rate
        assert text == "A consented speaker."
        assert language == "fr"
        return self.output


def test_pipeline_preprocesses_reference_and_returns_valid_output(tmp_path, monkeypatch):
    input_samples = np.sin(np.arange(24000, dtype=np.float32) * 0.02) * 0.1
    output_samples = np.sin(np.arange(24000, dtype=np.float32) * 0.03) * 0.2

    def fake_ffmpeg(_command, **_kwargs):
        source = Path(_command[_command.index("-i") + 1])
        target = Path(_command[-1])
        del source
        soundfile.write(target, input_samples, 16000, subtype="PCM_16")
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr("app.ml.audio_preprocessing.subprocess.run", fake_ffmpeg)
    generated, duration = generate_audio(
        FakeEngine(wav_bytes(24000, output_samples)),
        wav_bytes(16000, input_samples),
        "A consented speaker.",
        language="fr",
    )
    audio, sample_rate = soundfile.read(io.BytesIO(generated), dtype="float32")
    assert sample_rate == 24000
    assert audio.size > 0
    assert duration == pytest.approx(1.0, abs=1)
