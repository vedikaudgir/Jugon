import io
import wave

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.dependencies import get_db
from app.database.base import Base
from app.main import app
from app.core.rate_limit import (
    auth_rate_limit,
    generation_rate_limit,
    password_reset_rate_limit,
    upload_rate_limit,
)
from app.services import storage as storage_service


@pytest.fixture
def client(tmp_path, monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    test_sessions = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_db():
        session = test_sessions()
        try:
            yield session
        finally:
            session.close()

    storage_service._storage = storage_service.LocalStorage(str(tmp_path / "audio"))
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[auth_rate_limit] = lambda: None
    app.dependency_overrides[password_reset_rate_limit] = lambda: None
    app.dependency_overrides[upload_rate_limit] = lambda: None
    app.dependency_overrides[generation_rate_limit] = lambda: None
    monkeypatch.setattr("app.database.session.engine", engine)
    app.state.test_session_factory = test_sessions
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    del app.state.test_session_factory
    storage_service._storage = None
    Base.metadata.drop_all(engine)
    engine.dispose()


def wav_bytes(seconds: float = 0.25) -> bytes:
    output = io.BytesIO()
    with wave.open(output, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(16000)
        audio.writeframes(b"\0\0" * int(16000 * seconds))
    return output.getvalue()
