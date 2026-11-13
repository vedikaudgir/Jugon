from pathlib import Path

import pytest

from app.core.errors import ModelUnavailableError, StorageError
from app.ml.engine import UnavailableVoiceEngine
from app.services.storage import LocalStorage


def test_local_storage_rejects_traversal(tmp_path):
    storage = LocalStorage(str(tmp_path))
    with pytest.raises(StorageError):
        storage.put("../outside.wav", b"private", "audio/wav")


def test_local_storage_round_trip_and_delete(tmp_path):
    storage = LocalStorage(str(tmp_path))
    storage.put("users/user-1/voices/sample.wav", b"audio", "audio/wav")
    assert storage.read("users/user-1/voices/sample.wav") == b"audio"
    storage.delete("users/user-1/voices/sample.wav")
    assert not (Path(tmp_path) / "users/user-1/voices/sample.wav").exists()


def test_model_adapter_fails_explicitly_when_not_configured(tmp_path):
    engine = UnavailableVoiceEngine()
    with pytest.raises(ModelUnavailableError, match="non-commercial license"):
        engine.generate(tmp_path / "sample.wav", "A test sentence.")
