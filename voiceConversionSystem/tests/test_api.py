import io
import wave

from app.routers import generations as generation_router
from app.tasks import generation as generation_task
from app.core.errors import ModelUnavailableError
from tests.conftest import wav_bytes


def register(client, email="owner@example.com"):
    response = client.post(
        "/api/auth/register",
        json={
            "email": email,
            "password": "valid-password-123",
            "display_name": "Voice Owner",
            "terms_accepted": True,
        },
    )
    assert response.status_code == 201
    data = response.json()["data"]
    return data["access_token"], data["user"]


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def upload_voice(client, token, *, consent=True):
    return client.post(
        "/api/voices",
        headers=auth(token),
        data={"consent_confirmed": str(consent).lower(), "name": "Authorized sample"},
        files={"file": ("sample.wav", wav_bytes(), "audio/wav")},
    )


def test_registration_login_and_refresh_rotation(client):
    access_token, user = register(client)
    assert user["email"] == "owner@example.com"
    first_cookie = client.cookies.get("voiceforge_refresh")
    assert first_cookie

    response = client.post(
        "/api/auth/login",
        json={"email": "OWNER@example.com", "password": "valid-password-123"},
    )
    assert response.status_code == 200
    assert response.json()["data"]["user"]["id"] == user["id"]
    old_cookie = client.cookies.get("voiceforge_refresh")

    refreshed = client.post("/api/auth/refresh")
    assert refreshed.status_code == 200
    assert refreshed.json()["data"]["access_token"] != access_token
    assert client.cookies.get("voiceforge_refresh") != old_cookie

    logout = client.post(
        "/api/auth/logout",
        headers=auth(refreshed.json()["data"]["access_token"]),
    )
    assert logout.status_code == 200
    assert client.cookies.get("voiceforge_refresh") is None


def test_profile_preferences_password_change_and_account_deletion(client):
    token, user = register(client)
    headers = auth(token)

    profile = client.patch(
        "/api/users/me",
        headers=headers,
        json={"display_name": "Updated Voice Owner"},
    )
    assert profile.status_code == 200
    assert profile.json()["data"]["display_name"] == "Updated Voice Owner"

    preferences = client.patch(
        "/api/users/me/preferences",
        headers=headers,
        json={"theme": "light", "email_notifications": False},
    )
    assert preferences.json()["data"] == {
        "theme": "light",
        "email_notifications": False,
    }

    changed = client.post(
        "/api/users/me/password",
        headers=headers,
        json={"current_password": "valid-password-123", "new_password": "updated-password-456"},
    )
    assert changed.status_code == 200
    assert client.post(
        "/api/auth/login",
        json={"email": user["email"], "password": "valid-password-123"},
    ).status_code == 401
    new_login = client.post(
        "/api/auth/login",
        json={"email": user["email"], "password": "updated-password-456"},
    )
    assert new_login.status_code == 200

    deleted = client.request(
        "DELETE",
        "/api/users/me",
        headers=auth(new_login.json()["data"]["access_token"]),
        json={"current_password": "updated-password-456"},
    )
    assert deleted.status_code == 204
    assert client.get(
        "/api/users/me", headers=auth(new_login.json()["data"]["access_token"])
    ).status_code == 401


def test_user_resources_are_private_and_consent_is_required(client, monkeypatch):
    owner_token, owner = register(client)
    other_token, other = register(client, "other@example.com")

    denied = upload_voice(client, owner_token, consent=False)
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "VOICE_CONSENT_REQUIRED"

    upload = upload_voice(client, owner_token)
    assert upload.status_code == 201
    voice = upload.json()["data"]
    assert voice["consent_confirmed"] is True
    assert voice["format"] == "wav"
    assert voice["duration_seconds"] == 1

    preview = client.get(f"/api/voices/{voice['id']}/audio", headers=auth(owner_token))
    assert preview.status_code == 200
    assert preview.headers["content-type"] == "audio/wav"

    hidden_from_other_user = client.get(
        f"/api/voices/{voice['id']}", headers=auth(other_token)
    )
    assert hidden_from_other_user.status_code == 404

    monkeypatch.setattr(generation_router.process_generation, "delay", lambda _: None)
    created = client.post(
        "/api/generations",
        headers=auth(owner_token),
        json={"voice_sample_id": voice["id"], "text": "Permission-based test."},
    )
    assert created.status_code == 202
    generation_id = created.json()["data"]["id"]
    assert created.json()["data"]["status"] == "queued"
    assert created.json()["data"]["language"] == "en"

    private_generation = client.get(
        f"/api/generations/{generation_id}", headers=auth(other_token)
    )
    assert private_generation.status_code == 404

    own_history = client.get("/api/generations", headers=auth(owner_token))
    assert own_history.json()["data"][0]["id"] == generation_id
    assert own_history.json()["meta"]["total"] == 1

    deleted = client.delete(f"/api/voices/{voice['id']}", headers=auth(owner_token))
    assert deleted.status_code == 204
    assert client.get(f"/api/voices/{voice['id']}", headers=auth(owner_token)).status_code == 404
    assert owner["id"] != other["id"]


def test_upload_content_is_validated_not_extension(client):
    token, _ = register(client)
    response = client.post(
        "/api/voices",
        headers=auth(token),
        data={"consent_confirmed": "true"},
        files={"file": ("malicious.wav", b"<html>not audio</html>", "audio/wav")},
    )
    assert response.status_code == 415
    assert response.json()["error"]["code"] == "UNSUPPORTED_AUDIO_FORMAT"


def test_generation_queue_failure_is_reported(client, monkeypatch):
    token, _ = register(client)
    voice = upload_voice(client, token).json()["data"]

    def queue_unavailable(_):
        raise RuntimeError("private queue detail")

    monkeypatch.setattr(generation_router.process_generation, "delay", queue_unavailable)
    response = client.post(
        "/api/generations",
        headers=auth(token),
        json={"voice_sample_id": voice["id"], "text": "Test queue failure."},
    )
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "QUEUE_UNAVAILABLE"
    assert "private queue detail" not in response.text


def test_worker_persists_model_unavailable_status(client, monkeypatch):
    token, _ = register(client)
    voice = upload_voice(client, token).json()["data"]
    monkeypatch.setattr(generation_router.process_generation, "delay", lambda _: None)
    created = client.post(
        "/api/generations",
        headers=auth(token),
        json={"voice_sample_id": voice["id"], "text": "Model status test."},
    )
    generation_id = created.json()["data"]["id"]

    def unavailable(*_args, **_kwargs):
        raise ModelUnavailableError("No compatible trained voice model is configured.")

    monkeypatch.setattr(generation_task, "SessionLocal", client.app.state.test_session_factory)
    monkeypatch.setattr(generation_task, "generate_audio", unavailable)
    generation_task.process_generation.apply(args=[generation_id], throw=True).get()

    result = client.get(f"/api/generations/{generation_id}", headers=auth(token))
    assert result.json()["data"]["status"] == "failed"
    assert result.json()["data"]["error_code"] == "MODEL_UNAVAILABLE"


def test_worker_stores_playable_output_for_playback_and_download(client, monkeypatch):
    token, _ = register(client)
    voice = upload_voice(client, token).json()["data"]
    monkeypatch.setattr(generation_router.process_generation, "delay", lambda _: None)
    created = client.post(
        "/api/generations",
        headers=auth(token),
        json={
            "voice_sample_id": voice["id"],
            "text": "Stored output test.",
            "language": "fr",
        },
    )
    generation_id = created.json()["data"]["id"]

    output = io.BytesIO()
    with wave.open(output, "wb") as audio_file:
        audio_file.setnchannels(1)
        audio_file.setsampwidth(2)
        audio_file.setframerate(24000)
        audio_file.writeframes(b"\xe8\x03" * 24000)
    generated_wav = output.getvalue()
    monkeypatch.setattr(generation_task, "SessionLocal", client.app.state.test_session_factory)
    def generate_output(_engine, _reference, _text, *, language=None):
        assert language == "fr"
        return generated_wav, 1

    monkeypatch.setattr(generation_task, "generate_audio", generate_output)
    generation_task.process_generation.apply(args=[generation_id], throw=True).get()

    result = client.get(f"/api/generations/{generation_id}", headers=auth(token))
    metadata = result.json()["data"]
    assert metadata["status"] == "completed"
    assert metadata["language"] == "fr"
    assert metadata["output_mime_type"] == "audio/wav"
    assert metadata["output_size_bytes"] == len(generated_wav)

    playback = client.get(metadata["audio_url"], headers=auth(token))
    assert playback.status_code == 200
    assert playback.headers["content-type"] == "audio/wav"
    assert playback.content == generated_wav

    download = client.get(metadata["download_url"], headers=auth(token))
    assert download.status_code == 200
    assert "attachment" in download.headers["content-disposition"]
    assert download.content == generated_wav


def test_generation_rejects_blank_text(client):
    token, _ = register(client)
    voice = upload_voice(client, token).json()["data"]
    response = client.post(
        "/api/generations",
        headers=auth(token),
        json={"voice_sample_id": voice["id"], "text": " \n\t"},
    )
    assert response.status_code == 422
    assert "Text cannot be blank" in response.text


def test_generation_accepts_and_validates_selected_language(client, monkeypatch):
    token, _ = register(client)
    voice = upload_voice(client, token).json()["data"]
    monkeypatch.setattr(generation_router.process_generation, "delay", lambda _: None)

    supported = client.post(
        "/api/generations",
        headers=auth(token),
        json={"voice_sample_id": voice["id"], "text": "Bonjour.", "language": "FR"},
    )
    assert supported.status_code == 202
    assert supported.json()["data"]["language"] == "fr"

    unsupported = client.post(
        "/api/generations",
        headers=auth(token),
        json={"voice_sample_id": voice["id"], "text": "Hello.", "language": "xx"},
    )
    assert unsupported.status_code == 422


def test_validation_and_unauthenticated_responses_use_envelope(client):
    unauthorized = client.get("/api/users/me")
    assert unauthorized.status_code == 401
    assert unauthorized.json()["error"]["code"] == "AUTHENTICATION_REQUIRED"

    invalid = client.post(
        "/api/auth/register",
        json={"email": "not-an-email", "password": "short", "terms_accepted": False},
    )
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "VALIDATION_ERROR"
