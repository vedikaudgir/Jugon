import json
import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.responses import error
from app.routers import auth, downloads, generations, health, users, voices

settings = get_settings()


class JsonLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        request_id = getattr(record, "request_id", None)
        if request_id:
            payload["request_id"] = request_id
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=True)


handler = logging.StreamHandler()
handler.setFormatter(JsonLogFormatter())
logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
logger = logging.getLogger("jugon")


@asynccontextmanager
async def lifespan(_: FastAPI):
    logger.info("JUGON voice API starting", extra={"request_id": "startup"})
    yield
    logger.info("JUGON voice API stopped", extra={"request_id": "shutdown"})


app = FastAPI(
    title="JUGON Voice API",
    description=(
        "JUGON voice service for authenticated voice samples and speech generation. "
        "Generation requires a configured XTTS-v2 model and asynchronous worker."
    ),
    version="1.0.0",
    openapi_url="/openapi.json",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
    expose_headers=["X-Request-ID", "Content-Disposition"],
)


@app.middleware("http")
async def request_logging(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))[:100]
    request.state.request_id = request_id
    started = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        logger.exception(
            "Unhandled request exception",
            extra={"request_id": request_id},
        )
        raise
    elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
    response.headers["X-Request-ID"] = request_id
    logger.info(
        "HTTP request",
        extra={"request_id": request_id},
    )
    logger.info(
        json.dumps(
            {
                "event": "http_request",
                "method": request.method,
                "path": request.url.path,
                "status": response.status_code,
                "duration_ms": elapsed_ms,
            }
        ),
        extra={"request_id": request_id},
    )
    return response


@app.exception_handler(AppError)
async def app_error_handler(_: Request, exc: AppError):
    return JSONResponse(
        status_code=exc.status_code,
        content=error(exc.code, exc.message, data=exc.data),
        headers=exc.headers,
    )


@app.exception_handler(RequestValidationError)
async def validation_error_handler(_: Request, exc: RequestValidationError):
    issues = [
        {
            "field": ".".join(str(part) for part in item["loc"] if part != "body"),
            "message": item["msg"],
            "type": item["type"],
        }
        for item in exc.errors()
    ]
    return JSONResponse(
        status_code=422,
        content=error("VALIDATION_ERROR", "Request validation failed.", data={"issues": issues}),
    )


@app.exception_handler(StarletteHTTPException)
async def http_error_handler(_: Request, exc: StarletteHTTPException):
    messages = {
        401: ("AUTHENTICATION_REQUIRED", "Authentication is required."),
        403: ("FORBIDDEN", "You do not have permission to perform this action."),
        404: ("NOT_FOUND", "The requested resource was not found."),
        405: ("METHOD_NOT_ALLOWED", "This method is not allowed for the requested resource."),
    }
    code, message = messages.get(exc.status_code, ("HTTP_ERROR", str(exc.detail)))
    return JSONResponse(
        status_code=exc.status_code,
        content=error(code, message),
        headers=exc.headers,
    )


@app.exception_handler(Exception)
async def unexpected_error_handler(request: Request, exc: Exception):
    logger.exception(
        "Unexpected application error",
        extra={"request_id": getattr(request.state, "request_id", None)},
    )
    return JSONResponse(
        status_code=500,
        content=error("INTERNAL_SERVER_ERROR", "An unexpected server error occurred."),
    )


api = settings.api_prefix.rstrip("/")
app.include_router(auth.router, prefix=api)
app.include_router(users.router, prefix=api)
app.include_router(voices.router, prefix=api)
app.include_router(generations.router, prefix=api)
app.include_router(downloads.router, prefix=api)
app.include_router(health.router, prefix=api)


@app.get("/", include_in_schema=False)
def root():
    return {"service": "JUGON Voice API", "docs": "/docs", "health": f"{api}/health/live"}
