FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg libsndfile1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements-ml.txt requirements.txt ./
RUN pip install --no-cache-dir -r requirements-ml.txt
COPY . .
RUN mkdir -p /app/data \
    /home/app/.local/share/tts \
    /home/app/.cache/huggingface \
    && useradd --create-home --uid 10001 --user-group app \
    && chown -R app:app /app /home/app/.local /home/app/.cache
USER app

EXPOSE 8000
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
