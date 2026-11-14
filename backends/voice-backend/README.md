# JUGON Voice Service

FastAPI service for JUGON accounts, authorized voice samples, and AI speech generation. PostgreSQL stores account and job metadata; Redis provides request-rate counters and the Celery broker; audio files live in private local storage by default or an S3-compatible bucket. The Celery worker supports XTTS-v2 reference-speaker-conditioned speech generation; see [the ML pipeline guide](../../docs/ml-pipeline.md) for model setup, licensing, hardware, and evaluation.

## Local development

Requirements: Python 3.12+, Docker Compose, and ffmpeg/ffprobe. Install the optional XTTS dependencies and explicitly acknowledge the model license before enabling inference.

1. From the repository root, copy `backends/voice-backend/.env.example` to `backends/voice-backend/.env`. Replace `JWT_SECRET` and `POSTGRES_PASSWORD` with unique values. Set `FRONTEND_ORIGINS` to the exact browser origin that serves the frontend. Set `COOKIE_SECURE=true` when using HTTPS.
2. Start PostgreSQL and Redis and then build the API and worker:

   ```powershell
   docker compose --env-file backends/voice-backend/.env -f infrastructure/docker-compose.yml up --build
   ```

   The API applies Alembic migrations before starting. The worker shares the private audio volume with the API. Swagger UI is at `http://localhost:8000/docs`; readiness is at `/api/health/ready`.

3. Serve the JUGON static frontend from the `frontend` directory (for example, run `python -m http.server 5173` after changing to that directory). On localhost, JUGON defaults to the voice API at `http://localhost:8000/api` and the music & mood API at `http://localhost:5028/api`. Override these with `window.JUGON_API_BASE` and `window.JUGON_PLAYLIST_API_BASE` before `app.js`. The previous `window.VOICEFORGE_API_BASE` and `window.MOOD_PLAYLIST_API_BASE` settings remain supported as fallbacks. The frontend calls `/Playlists` and `/Songs` on the .NET backend; configure its `AllowedOrigins` setting to include the frontend's exact origin. For the voice API, add the frontend origin to `FRONTEND_ORIGINS`; credentialed refresh-cookie requests require HTTPS in production. For a same-origin production deployment, set `window.JUGON_API_BASE` to `/api` and configure `window.JUGON_PLAYLIST_API_BASE` to the deployed .NET API.

The Compose stack includes XTTS and CPU-capable PyTorch, so the image is large. Model weights are cached in persistent Docker volumes and fetched on first use. A GPU deployment needs a compatible NVIDIA container runtime, CUDA/PyTorch build, model artifacts and driver setup. Keep model artifacts trusted and outside Git.

### Run the API without Docker

From the repository root, change to `backends/voice-backend`, create and activate a virtual environment, install dependencies, configure `.env`, and run PostgreSQL and Redis:

```powershell
Set-Location backends\voice-backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
alembic upgrade head
uvicorn app.main:app --reload
```

In another terminal, change to `backends/voice-backend` and run:

```powershell
.\.venv\Scripts\Activate.ps1
celery -A app.tasks.celery_app:celery_app worker --loglevel=INFO --concurrency=1
```

Install `ffmpeg`/`ffprobe` on the host for WebM, MP3, and M4A validation and conversion. WAV and OGG inspection use Python audio readers, and OGG references can be preprocessed without ffmpeg.

## Model integration

Install `requirements-ml.txt` in the worker environment, review the XTTS-v2
non-commercial license, and set `VOICE_MODEL_LICENSE_ACCEPTED=true` only when
your use is permitted. The worker downloads XTTS-v2 on first use or can load a
local model directory. Inference uses the configured language, extracts speaker
conditioning from preprocessed reference audio, and stores actual generated WAV
output. Jobs fail explicitly if configuration, model loading, or inference
fails; the system never substitutes a generic speaker. See [the ML pipeline guide](../../docs/ml-pipeline.md).

## API contract

All JSON responses use `{ "data": ... }`; errors use `{ "error": { "code": "...", "message": "...", "data": ... } }`. Authenticated routes require `Authorization: Bearer <access_token>`. Refresh tokens are rotated in an HttpOnly, SameSite cookie at `/api/auth`; the frontend sends credentialed requests. Audio responses are private and require a bearer token.

| Method | Endpoint | Purpose |
|---|---|---|
| POST | `/api/auth/register` | JSON: `email`, `password` (10–128 chars), `terms_accepted`, optional `display_name`; creates account and session |
| POST | `/api/auth/login` | JSON: `email`, `password`; returns an access token and sets refresh cookie |
| POST | `/api/auth/refresh` | Rotates the HttpOnly refresh cookie and returns a new access token |
| POST | `/api/auth/logout` | Authenticated; revokes refresh session and clears cookie |
| POST | `/api/auth/password-reset/request` | JSON: `email`; requires configured SMTP |
| POST | `/api/auth/password-reset/confirm` | JSON: `token`, `password` |
| GET/PATCH | `/api/users/me` | Read or update own profile |
| PATCH | `/api/users/me/preferences` | JSON: `theme`, `email_notifications` |
| POST | `/api/users/me/password` | JSON: `current_password`, `new_password`; revokes refresh sessions |
| DELETE | `/api/users/me` | JSON: `current_password`; removes account and its stored audio |
| POST | `/api/voices` | Multipart: `file`, `consent_confirmed=true`, optional `name`; detects format from content |
| GET | `/api/voices?limit=50&offset=0` | List own saved samples |
| GET | `/api/voices/{voice_id}` | Get own sample metadata |
| GET | `/api/voices/{voice_id}/audio` | Stream own original sample |
| PATCH | `/api/voices/{voice_id}` | JSON: `name` |
| DELETE | `/api/voices/{voice_id}` | Delete own sample |
| POST | `/api/generations` | JSON: `voice_sample_id`, `text`, optional XTTS `language` (defaults to `VOICE_MODEL_LANGUAGE`); returns HTTP 202 and queued job |
| GET | `/api/generations?limit=50&offset=0` | List own generation jobs |
| GET | `/api/generations/{generation_id}` | Poll own job status |
| GET | `/api/generations/{generation_id}/audio` | Play completed audio |
| GET | `/api/downloads/generations/{generation_id}` | Download completed audio |
| DELETE | `/api/generations/{generation_id}` | Delete own job and output |
| GET | `/api/health/live` | Liveness |
| GET | `/api/health/ready` | PostgreSQL, Redis and model configuration status |

Generation states are `queued`, `processing`, `completed`, and `failed`. A missing model produces `failed` with `error_code=MODEL_UNAVAILABLE`. Queue, media validation, and storage failures are reported explicitly. List responses include `{ "meta": { "limit", "offset", "total" } }`.

## Migrations

```powershell
alembic upgrade head
alembic current
alembic revision --autogenerate -m "describe change"
```

Review generated migrations before applying them to a production database. Back up PostgreSQL and audio object storage before deployment changes.

## Tests

```powershell
python -m pip install -r requirements-dev.txt
pytest
```

The tests use isolated SQLite and temporary local storage, override rate-limit and queue boundaries, and verify model API calls through a test double. Run the real-model smoke test with `python -m scripts.generate_voice` and an authorized reference WAV after installing model dependencies and weights.

## Production checklist

- Set unique secrets and database credentials; keep `.env`, audio, and model files out of source control.
- Terminate TLS at a trusted reverse proxy; set `COOKIE_SECURE=true`, `APP_ENV=production`, and exact `FRONTEND_ORIGINS`.
- Use managed PostgreSQL/Redis and S3-compatible private buckets with encryption, lifecycle policies, access logging, and backups.
- Configure SMTP and a real password-reset URL before advertising password recovery.
- Add abuse monitoring, user verification, consent review/reporting, retention/deletion policy, and operational limits before public launch.
- Review legal placeholders in the frontend and obtain jurisdiction-appropriate legal review.
- Install only trusted model artifacts and review the model's terms and voice consent/retention safeguards.
