"""
PAMASMMA v4.2 — FastAPI application.
"""
import asyncio
import time
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.asset_memory.router import router as asset_memory_router
from app.auth.router import router as auth_router
from app.background.worker import run as run_background_worker
from app.browser_automation.router import router as browser_automation_router
from app.config import get_settings
from app.creative_workspace.router import router as creative_workspace_router
from app.database import close_db, init_db, pg_event_bus
from app.events.handlers import (
    handle_cognitive_invocation,
    handle_cognitive_outcome,
    handle_override_queue,
    handle_scheduler_event,
)
from app.image_studio.router import router as image_studio_router
from app.integrations.router import router as integrations_router
from app.intelligence.providers.http_client import close_provider_http_client
from app.jarvis.router import router as jarvis_router
from app.knowledge.router import router as knowledge_router
from app.media.composition import router as media_composition_router
from app.media.router import router as media_router
from app.middleware.image_upload_limit import ImageUploadLimitMiddleware
from app.middleware.logging import LoggingMiddleware
from app.middleware.rate_limit import RateLimitMiddleware
from app.persona.router import router as persona_router
from app.redis_client import close_redis
from app.routers.cognitive import router as cognitive_router
from app.routers.contacts import communications_router, contacts_router
from app.routers.events import broadcast
from app.routers.events import router as events_router
from app.routers.health import router as health_router
from app.routers.jobs import router as jobs_router
from app.routers.prime import router as prime_router
from app.routers.projects import router as projects_router
from app.scheduler.qstash_router import router as qstash_scheduler_router
from app.social.router import router as social_router
from app.social.whatsapp.webhook import router as whatsapp_webhook_router
from app.web_intelligence.router import router as web_intelligence_router

settings = get_settings()


async def _connect_event_bus_with_retry() -> None:
    """Connect the optional PostgreSQL event listener outside API startup."""
    delay_seconds = 1
    while True:
        try:
            await pg_event_bus.connect()
            await pg_event_bus.start_listening()
            log.info("PostgreSQL event bus listening")
            return
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("PostgreSQL event bus unavailable; retrying in background")
            try:
                await pg_event_bus.disconnect()
            except Exception:
                log.exception("PostgreSQL event bus cleanup failed")
            await asyncio.sleep(delay_seconds)
            delay_seconds = min(delay_seconds * 2, 30)


structlog.configure(
    processors=[
        structlog.contextvars.merge_contextvars,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.stdlib.add_log_level,
        structlog.processors.JSONRenderer(),
    ],
    logger_factory=structlog.PrintLoggerFactory(),
)
log = structlog.get_logger()


@asynccontextmanager
async def lifespan(app: FastAPI):
    log.info(
        "PAMASMMA starting",
        version=settings.app_version,
        env=settings.app_env,
        persistence=settings.persistence_mode,
        intelligence=settings.model_provider,
    )

    # The database is required for authentication and is verified before the
    # API accepts traffic. The event listener is optional for login, so connect
    # it asynchronously and retry without holding up application startup.
    await init_db()

    pg_event_bus.subscribe("cognitive_invocation", handle_cognitive_invocation)
    pg_event_bus.subscribe("cognitive_outcome", handle_cognitive_outcome)
    pg_event_bus.subscribe("override_queue", handle_override_queue)
    pg_event_bus.subscribe("scheduler_event", handle_scheduler_event)

    for channel in ("cognitive_invocation", "cognitive_outcome", "override_queue", "scheduler_event"):
        pg_event_bus.subscribe(channel, broadcast)
    event_bus_task = asyncio.create_task(_connect_event_bus_with_retry())
    worker_stop = asyncio.Event()
    worker_task = asyncio.create_task(run_background_worker(worker_stop)) if settings.is_persistent else None
    if worker_task is not None:
        log.info("Durable background worker started inside the API service")
    else:
        log.warning("Background worker disabled: persistent PostgreSQL is required")

    if settings.qstash_scheduler_enabled:
        log.info("Recurring jobs are delivered through signed QStash callbacks")
    elif settings.scheduler_enabled:
        log.info("Recurring jobs are managed by the APScheduler worker process")
    else:
        log.warning("Recurring jobs are disabled: no scheduler owner is configured")


    yield

    worker_stop.set()
    if worker_task is not None:
        try:
            await asyncio.wait_for(worker_task, timeout=10)
        except TimeoutError:
            worker_task.cancel()
            await asyncio.gather(worker_task, return_exceptions=True)
    event_bus_task.cancel()
    await asyncio.gather(event_bus_task, return_exceptions=True)
    await pg_event_bus.disconnect()
    await close_redis()
    await close_provider_http_client()
    await close_db()
    log.info("PAMASMMA shutdown complete")


def create_app() -> FastAPI:
    app = FastAPI(
        title="PAMASMMA",
        description="Governed Synthetic Executive Intelligence — Cirvanna",
        version=settings.app_version,
        lifespan=lifespan,
        docs_url="/docs" if not settings.is_production else None,
        redoc_url=None,
    )

    app.add_middleware(ImageUploadLimitMiddleware, max_bytes=8 * 1024 * 1024 + 64 * 1024)
    app.add_middleware(LoggingMiddleware)
    app.add_middleware(RateLimitMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization","Content-Type","X-Enrollment-Token","X-Request-ID"],
        expose_headers=["X-Request-ID","X-Response-Time-Ms","X-RateLimit-Remaining"],
    )

    @app.middleware("http")
    async def add_timing(request: Request, call_next):
        start=time.perf_counter()
        response=await call_next(request)
        response.headers["X-Response-Time-Ms"] = f"{(time.perf_counter()-start)*1000:.2f}"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        return response

    @app.exception_handler(Exception)
    async def global_exception_handler(request: Request, exc: Exception):
        log.error("Unhandled exception", path=request.url.path, error=str(exc))
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail":"Internal server error.","path":str(request.url.path)},
        )

    @app.get("/", include_in_schema=False)
    @app.head("/", include_in_schema=False)
    async def root_health():
        """Lightweight root probe for hosting platforms and uptime monitors."""
        return {"service": "PAMASMMA API", "status": "ok", "health": "/health/live"}

    app.include_router(health_router)
    app.include_router(qstash_scheduler_router)
    app.include_router(auth_router, prefix="/api/v1")
    app.include_router(asset_memory_router, prefix="/api/v1")
    app.include_router(cognitive_router, prefix="/api/v1")
    app.include_router(events_router, prefix="/api/v1")
    app.include_router(knowledge_router, prefix="/api/v1")
    app.include_router(persona_router, prefix="/api/v1")
    app.include_router(image_studio_router, prefix="/api/v1")
    app.include_router(creative_workspace_router, prefix="/api/v1")
    app.include_router(media_router, prefix="/api/v1")
    app.include_router(media_composition_router, prefix="/api/v1")
    app.include_router(social_router, prefix="/api/v1")
    app.include_router(whatsapp_webhook_router, prefix="/api/v1")
    app.include_router(integrations_router, prefix="/api/v1")
    app.include_router(jarvis_router, prefix="/api/v1")
    app.include_router(web_intelligence_router, prefix="/api/v1")
    app.include_router(browser_automation_router, prefix="/api/v1")
    app.include_router(projects_router, prefix="/api/v1")
    app.include_router(jobs_router, prefix="/api/v1")
    app.include_router(contacts_router, prefix="/api/v1")
    app.include_router(communications_router, prefix="/api/v1")
    app.include_router(prime_router, prefix="/api/v1")
    return app


app = create_app()
