from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from sqlalchemy import text

from app.api.v1.router import router as v1_router
from app.core.checkpointer import close_checkpointer
from app.core.config import settings
from app.core.db import engine
from app.core.logging import configure_logging
from app.core.metrics import render_metrics
from app.core.minio_client import ensure_bucket
from app.core.queue import close_arq_pool
from app.core.redis import redis
from app.core.secrets_guard import enforce_strong_secrets
from app.core.telemetry import instrument_fastapi
from app.middleware import RequestIdMiddleware


@asynccontextmanager
async def lifespan(_app: FastAPI):
    configure_logging()
    enforce_strong_secrets(
        enabled=settings.require_strong_secrets,
        jwt_secret=settings.jwt_secret,
        database_url=settings.database_url,
        minio_root_password=settings.minio_root_password,
        openrouter_api_key=settings.openrouter_api_key,
        grafana_admin_password=settings.grafana_admin_password,
    )
    try:
        ensure_bucket()
    except Exception:
        pass
    yield
    await close_arq_pool()
    await close_checkpointer()
    await engine.dispose()
    await redis.aclose()


app = FastAPI(
    title="AI Agent OS Gateway",
    version="1.0.0",
    lifespan=lifespan,
    redirect_slashes=False,
)
app.add_middleware(RequestIdMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:8080"],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Request-Id"],
)
app.include_router(v1_router, prefix="/api/v1")
instrument_fastapi(app)


@app.get("/metrics")
async def metrics() -> Response:
    body, content_type = render_metrics()
    return Response(content=body, media_type=content_type)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/ready")
async def ready() -> JSONResponse:
    checks = {"postgres": False, "redis": False}
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        checks["postgres"] = True
    except Exception:
        pass
    try:
        checks["redis"] = bool(await redis.ping())
    except Exception:
        pass
    ok = all(checks.values())
    return JSONResponse(
        status_code=200 if ok else 503,
        content={"status": "ok" if ok else "degraded", "checks": checks},
    )
