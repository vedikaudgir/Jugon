# JUGON (呪言) — Find your sound.

JUGON brings mood-based music discovery and consent-first AI voice generation together in one audio workspace. Build playlists around moods, manage songs, save authorized voice samples, and generate speech from text using the configured XTTS-v2 model.

## Architecture

- **Frontend** — Static HTML, CSS, and JavaScript in `frontend/`. It connects to both APIs and presents music, voice, and account features as one product.
- **Music & mood API** — ASP.NET Core API in `backends/playlist-backend/` for playlist and song management.
- **Voice API** — FastAPI service in `backends/voice-backend/` for accounts, voice samples, and generation jobs. Celery workers process generation jobs through Redis; PostgreSQL stores account and job metadata.
- **Private audio storage** — Local storage by default, with S3-compatible storage support.
- **Infrastructure** — `infrastructure/docker-compose.yml` runs the voice API, worker, PostgreSQL, and Redis. The Compose project name and named volumes remain unchanged to preserve existing data.

The .NET solution and project retain their existing `MoodPlaylistManager` identifiers for compatibility; they are implementation names, not separate product branding.

Existing PostgreSQL database defaults, the JWT issuer, and the refresh-cookie identifier are also retained so deployments can reuse existing data and sessions. These are internal compatibility identifiers, not user-facing brand names.

## Local development

### Start the voice services

From the repository root, create the local environment file from the example and replace the placeholder secrets:

```powershell
Copy-Item backends\voice-backend\.env.example backends\voice-backend\.env
```

Start the FastAPI service, Celery worker, PostgreSQL, and Redis:

```powershell
docker compose --env-file backends/voice-backend/.env -f infrastructure/docker-compose.yml up --build
```

The voice API documentation is at `http://localhost:8000/docs`; readiness is at `http://localhost:8000/api/health/ready`. Compose mounts optional local model files from `backends/voice-backend/models`.

### Start the music & mood API

In another terminal from the repository root:

```powershell
dotnet run --project backends\playlist-backend\MoodPlaylistManager.csproj --launch-profile http
```

The API listens at `http://localhost:5028`; Swagger is at `/swagger`.

### Serve the JUGON frontend

In another terminal:

```powershell
Set-Location frontend
python -m http.server 5173
```

Open `http://localhost:5173`. By default, the frontend connects to the voice API at `http://localhost:8000/api` and the music API at `http://localhost:5028/api`. Configure `window.JUGON_API_BASE` and `window.JUGON_PLAYLIST_API_BASE` before `app.js` to override those URLs. The prior `window.VOICEFORGE_API_BASE` and `window.MOOD_PLAYLIST_API_BASE` settings remain supported as fallbacks for existing deployments.

### Run the voice backend without Docker

Run PostgreSQL and Redis separately, then from the repository root:

```powershell
Set-Location backends\voice-backend
Copy-Item .env.example .env
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
alembic upgrade head
uvicorn app.main:app --reload
```

Run the Celery worker in another terminal from `backends/voice-backend`:

```powershell
.\.venv\Scripts\Activate.ps1
celery -A app.tasks.celery_app:celery_app worker --loglevel=INFO --concurrency=1
```

For XTTS-v2 inference, install `requirements-ml.txt`, review the model license, and configure model acceptance and storage settings in `.env`. See [the ML pipeline guide](docs/ml-pipeline.md) and [the JUGON Voice API guide](docs/api.md).

## Build and tests

Build the .NET project from the repository root:

```powershell
dotnet build MoodPlaylistManager.sln
```

Run the voice backend tests from its directory:

```powershell
Set-Location backends\voice-backend
python -m pip install -r requirements-dev.txt
pytest
```
