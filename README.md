# Voice Cloning and Playlists

This repository contains a static frontend and two independent backends:

- **Playlist backend** — ASP.NET Core API for playlists and songs.
- **Voice backend** — FastAPI API for accounts, voice samples, and audio generation; Celery handles background generation with Redis. PostgreSQL stores account and job metadata.
- **Frontend** — The existing static VoiceForge and Mood Playlist Manager interface. Its design and behavior are preserved.

## Repository layout

```text
frontend/                       Static HTML, CSS, and JavaScript
backends/playlist-backend/      ASP.NET Core project, migrations, and settings
backends/voice-backend/         FastAPI app, ML pipeline, tasks, migrations, and tests
infrastructure/docker-compose.yml
docs/                           API and ML pipeline documentation
MoodPlaylistManager.sln         Root .NET solution
```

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

The API documentation is at `http://localhost:8000/docs`; readiness is at `http://localhost:8000/api/health/ready`. Compose retains the original project name so existing named database, audio, and model-cache volumes continue to be used. It mounts optional local model files from `backends/voice-backend/models`.

### Start the playlist API

In another terminal from the repository root:

```powershell
dotnet run --project backends\playlist-backend\MoodPlaylistManager.csproj --launch-profile http
```

The API listens at `http://localhost:5028`; Swagger is at `/swagger`.

### Serve the frontend

In another terminal:

```powershell
Set-Location frontend
python -m http.server 5173
```

Open `http://localhost:5173`. The existing frontend defaults to the voice API at `http://localhost:8000/api` and the playlist API at `http://localhost:5028/api`. Both backend configurations already allow the frontend's default local origin, `http://localhost:5173`.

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

For XTTS-v2 inference, install `requirements-ml.txt`, review the model license, and configure the model acceptance and storage settings in `.env`. See [the ML pipeline guide](docs/ml-pipeline.md) and [the Voice API guide](docs/api.md).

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
