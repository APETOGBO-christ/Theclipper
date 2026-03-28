"""
Refactored FastAPI application with proper layered architecture.
"""

from contextlib import asynccontextmanager
from pathlib import Path
import logging
import time

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.ext.asyncio import AsyncSession

from .api.routes import tasks
from .api.routes.admin import router as admin_router
from .config import Config, get_config, set_config_override
from .database import close_db, configure_database, get_db, init_db
from .middleware import CacheControlMiddleware, SecurityHeadersMiddleware
from .observability import (
    TRACE_HEADER,
    capture_exception,
    clear_trace_id,
    configure_logging,
    generate_trace_id,
    get_trace_id,
    init_metrics,
    init_sentry,
    set_trace_id,
)
from .workers.job_queue import JobQueue

configure_logging()

logger = logging.getLogger(__name__)


def create_app(
    *,
    config: Config | None = None,
    session_maker=None,
    queue_adapter=JobQueue,
):
    runtime_config = config or get_config()
    set_config_override(runtime_config)
    if session_maker is not None:
        configure_database(
            session_maker=session_maker,
            engine=session_maker.kw.get("bind"),
        )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        logger.info("Starting SupoClip API")

        sentry_enabled = init_sentry(
            environment=runtime_config.sentry_environment,
            traces_sample_rate=runtime_config.sentry_traces_sample_rate,
            enable_performance=True,
        )
        if sentry_enabled:
            logger.info("Sentry error tracking initialized")

        metrics_enabled = init_metrics(
            service_name=runtime_config.otel_service_name,
            enabled=runtime_config.otel_metrics_enabled,
            prometheus_port=runtime_config.otel_metrics_port,
            prometheus_addr=runtime_config.otel_metrics_host,
        )
        if metrics_enabled:
            logger.info("OpenTelemetry metrics initialized")

        try:
            await init_db()
            logger.info("Database initialized")

            await queue_adapter.get_pool()
            logger.info("Job queue initialized")

            yield
        finally:
            logger.info("Shutting down SupoClip API")
            await close_db()
            await queue_adapter.close_pool()
            logger.info("Cleanup complete")

    app = FastAPI(
        title="SupoClip API",
        description="Refactored Python backend for SupoClip with async job processing",
        version="0.2.0",
        lifespan=lifespan,
    )
    app.state.queue_adapter = queue_adapter
    app.state.config = runtime_config

    app.add_middleware(
        CORSMiddleware,
        allow_origins=runtime_config.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=[
            "Content-Type",
            "Authorization",
            "x-supoclip-user-id",
            "x-supoclip-ts",
            "x-supoclip-signature",
            "x-trace-id",
            "user_id",
        ],
        expose_headers=["x-trace-id"],
    )
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(CacheControlMiddleware)

    @app.middleware("http")
    async def trace_and_request_logging_middleware(request: Request, call_next):
        trace_id = request.headers.get(TRACE_HEADER) or generate_trace_id()
        set_trace_id(trace_id)
        started_at = time.perf_counter()

        logger.info("Incoming request %s %s", request.method, request.url.path)

        try:
            response = await call_next(request)
        except Exception:
            logger.exception("Unhandled exception while processing request")
            clear_trace_id()
            raise

        elapsed_ms = round((time.perf_counter() - started_at) * 1000, 2)
        response.headers[TRACE_HEADER] = trace_id
        logger.info(
            "Completed request %s %s with status %s in %sms",
            request.method,
            request.url.path,
            response.status_code,
            elapsed_ms,
        )
        clear_trace_id()
        return response

    @app.exception_handler(HTTPException)
    async def http_exception_handler(_: Request, exc: HTTPException):
        trace_id = get_trace_id()
        logger.warning(
            "HTTP exception: status=%s detail=%s", exc.status_code, exc.detail
        )
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.detail, "trace_id": trace_id},
            headers={TRACE_HEADER: trace_id},
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(_: Request, exc: RequestValidationError):
        trace_id = get_trace_id()
        logger.warning("Validation error: %s", exc.errors())
        return JSONResponse(
            status_code=422,
            content={"detail": exc.errors(), "trace_id": trace_id},
            headers={TRACE_HEADER: trace_id},
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(_: Request, exc: Exception):
        trace_id = get_trace_id()
        logger.error("Unhandled server error: %s", exc, exc_info=True)
        capture_exception(exc, context={"trace_id": trace_id})

        return JSONResponse(
            status_code=500,
            content={
                "detail": "An internal server error occurred. Contact support with the trace ID.",
                "trace_id": trace_id,
            },
            headers={TRACE_HEADER: trace_id},
        )

    clips_dir = Path(runtime_config.temp_dir) / "clips"
    clips_dir.mkdir(parents=True, exist_ok=True)
    app.mount("/clips", StaticFiles(directory=str(clips_dir)), name="clips")

    app.include_router(tasks.router)
    app.include_router(admin_router)

    from .api.routes.billing import router as billing_router
    from .api.routes.feedback import router as feedback_router
    from .api.routes.media import router as media_router

    app.include_router(media_router)
    app.include_router(feedback_router)
    app.include_router(billing_router)

    @app.get("/")
    def read_root():
        return {
            "name": "SupoClip API",
            "version": "0.2.0",
            "status": "running",
            "docs": "/docs",
            "architecture": "refactored with job queue",
        }

    @app.get("/health")
    async def health_check():
        return {"status": "healthy"}

    @app.get("/health/db")
    async def check_database_health(db: AsyncSession = Depends(get_db)):
        from sqlalchemy import text

        try:
            await db.execute(text("SELECT 1"))
            return {"status": "healthy", "database": "connected"}
        except Exception as exc:
            return {
                "status": "unhealthy",
                "database": "disconnected",
                "error": str(exc),
            }

    @app.get("/health/redis")
    async def check_redis_health():
        try:
            pool = await app.state.queue_adapter.get_pool()
            await pool.ping()
            return {"status": "healthy", "redis": "connected"}
        except Exception as exc:
            return {
                "status": "unhealthy",
                "redis": "disconnected",
                "error": str(exc),
            }

    return app


app = create_app()
