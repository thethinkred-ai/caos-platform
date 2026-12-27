import logging

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi.errors import RateLimitExceeded
from slowapi import _rate_limit_exceeded_handler

from .config import get_settings
from .db import Base, engine
from .errors import DomainError
from .models import Feedback
from .rate_limit import limiter
from .routers import activities, ai, auth, catalog, challenges, export, resources, vk, yandex, commitments, competences, dashboard, delegations, entities, feedback, google, goal_graph, goal_lifecycle, goal_participation, knowledge, links, notifications, profile, results, search, stepik

settings = get_settings()

# Basic operational logging: level from settings, timestamps included.
LOG_LEVEL = "DEBUG" if settings.debug else "INFO"
logging.basicConfig(
    level=LOG_LEVEL,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("caos")
if settings.database_url.startswith("sqlite"):
    # Dev/test convenience only; production schema is managed by Alembic
    # (create_all cannot evolve existing tables).
    Base.metadata.create_all(bind=engine)

app = FastAPI(
    title="CAOS API",
    version="0.1.0",
    docs_url="/docs" if settings.debug else None,
    redoc_url="/redoc" if settings.debug else None,
    openapi_url="/openapi.json" if settings.debug else None,
)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)


@app.on_event("startup")
def ensure_feedback_table() -> None:
    """Таблица обратной связи создаётся идемпотентно.

    Миграции в проде применяются вручную, и сбор обратной связи не должен
    зависеть от того, прогнали ли их после деплоя. checkfirst делает вызов
    безопасным при повторном старте.
    """
    try:
        Feedback.__table__.create(bind=engine, checkfirst=True)
    except Exception:  # noqa: BLE001 — база может быть недоступна в момент старта
        logger.exception("Не удалось проверить таблицу feedback")


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Log the full traceback server-side; return a generic 500 without
    internals."""
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Внутренняя ошибка сервера"})


@app.exception_handler(DomainError)
async def domain_error_handler(request: Request, exc: DomainError) -> JSONResponse:
    """detail stays a human string (frontend compatibility); code is the
    stable machine-readable contract (Track E2)."""
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.message, "code": exc.code})

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def security_headers_middleware(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "geolocation=()"
    if "https" in settings.frontend_url:
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "caos-api"}


app.include_router(auth.router, prefix="/api/v1/auth", tags=["auth"])
app.include_router(entities.router, prefix="/api/v1", tags=["entities"])
app.include_router(goal_graph.router, prefix="/api/v1", tags=["goal-graph"])
app.include_router(goal_lifecycle.router, prefix="/api/v1", tags=["goal-lifecycle"])
app.include_router(goal_participation.router, prefix="/api/v1", tags=["goal-participation"])
app.include_router(commitments.router, prefix="/api/v1", tags=["commitments"])
app.include_router(results.router, prefix="/api/v1", tags=["results"])
app.include_router(challenges.router, prefix="/api/v1", tags=["challenges"])
app.include_router(links.router, prefix="/api/v1", tags=["links"])
app.include_router(delegations.router, prefix="/api/v1", tags=["delegations"])
app.include_router(activities.router, prefix="/api/v1", tags=["activities"])
app.include_router(resources.router, prefix="/api/v1", tags=["resources"])
app.include_router(export.router, prefix="/api/v1", tags=["export"])
app.include_router(search.router, prefix="/api/v1", tags=["search"])
app.include_router(knowledge.router, prefix="/api/v1", tags=["knowledge"])
app.include_router(dashboard.router, prefix="/api/v1", tags=["dashboard"])
app.include_router(ai.router, prefix="/api/v1", tags=["ai"])
app.include_router(notifications.router, prefix="/api/v1", tags=["notifications"])
app.include_router(competences.router, prefix="/api/v1", tags=["competences"])
app.include_router(stepik.router, prefix="/api/v1", tags=["stepik"])
app.include_router(vk.router, prefix="/api/v1", tags=["vk"])
app.include_router(yandex.router, prefix="/api/v1", tags=["yandex"])
app.include_router(google.router, prefix="/api/v1", tags=["google"])
app.include_router(profile.router, prefix="/api/v1", tags=["profile"])
app.include_router(feedback.router, prefix="/api/v1", tags=["feedback"])
app.include_router(catalog.router, prefix="/api/v1", tags=["catalog"])
