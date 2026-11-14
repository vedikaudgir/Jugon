# JUGON Voice API

The voice service provides JUGON account, authorized voice-sample, and speech-generation APIs. The complete route list, request fields, deployment instructions, and model adapter contract are documented in the [voice backend README](../backends/voice-backend/README.md). Open `/docs` on a running API for interactive OpenAPI documentation.

## Generation lifecycle

1. Register/login; keep the returned access token in memory and send it as a bearer token. The refresh token is an HttpOnly cookie.
2. Upload an authorized sample to `POST /api/voices` as multipart data with fields `file`, `consent_confirmed=true`, and optional `name`.
3. Create a job using `POST /api/generations` with JSON `{ "voice_sample_id": "<owned sample ID>", "text": "...", "language": "en" }`. `language` is optional and defaults to `VOICE_MODEL_LANGUAGE`.
4. Poll `GET /api/generations/{id}`. Responses are scoped to the authenticated owner.
5. On `completed`, request the private audio endpoint with the access token; use the response bytes for a browser audio object URL or download.

An unconfigured model completes as a **failed job** with `MODEL_UNAVAILABLE`; no placeholder audio is returned. Generation rows, uploaded voice sample metadata, and refresh sessions are stored in PostgreSQL. Binary audio remains in private local or S3-compatible storage, never in the database.
