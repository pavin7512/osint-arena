"""FastAPI application entry point for PHOTO OSINT ARENA."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError

from app.api import admin, auth, challenges, competition, evaluations, participants, submissions
from app.core.config import get_settings
from app.core.middleware import SecurityAndSizeMiddleware
from app.database.base import utcnow
from app.database.session import SessionLocal, engine
from app.models import Role, User

settings = get_settings()
logger = logging.getLogger("photo_osint_arena")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


def _ensure_bootstrap_admin() -> None:
    if not (settings.bootstrap_admin_email and settings.bootstrap_admin_username and settings.bootstrap_admin_password):
        return
    with SessionLocal() as db:
        existing_admin = db.execute(select(User).where(User.role == Role.ADMIN)).scalars().first()
        if existing_admin is not None:
            return
        from app.services.auth_service import create_admin_account

        try:
            create_admin_account(
                db,
                email=settings.bootstrap_admin_email,
                username=settings.bootstrap_admin_username,
                full_name=settings.bootstrap_admin_name,
                password=settings.bootstrap_admin_password,
                must_change_password=False,
            )
            logger.info("Bootstrap administrator account created: %s", settings.bootstrap_admin_username)
        except HTTPException as exc:
            raise RuntimeError(f"Bootstrap admin could not be created: {exc.detail}") from exc


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Tables are created by Alembic migrations (run `alembic upgrade head` before startup).
    try:
        from app.services.competition_service import get_competition

        with SessionLocal() as db:
            get_competition(db)
    except SQLAlchemyError as exc:
        logger.error("Database is not ready. Run `alembic upgrade head` first. Error: %s", exc.__class__.__name__)
        raise
    _ensure_bootstrap_admin()
    yield
    engine.dispose()


app = FastAPI(
    title="PHOTO OSINT ARENA API",
    description=(
        "Backend for an inter-college Photo OSINT competition. One continuous competition session, "
        "multiple evaluated attempts, private organiser leaderboard and server-side timing."
    ),
    version=settings.app_version,
    lifespan=lifespan,
    docs_url=None if settings.is_production else "/docs",
    redoc_url=None if settings.is_production else "/redoc",
    openapi_url=None if settings.is_production else "/openapi.json",
)

# Innermost middleware is added first.
app.add_middleware(SecurityAndSizeMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept"],
    expose_headers=["Content-Disposition"],
    max_age=600,
)

if settings.trusted_host_list and settings.trusted_host_list != ["*"]:
    from starlette.middleware.trustedhost import TrustedHostMiddleware

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.trusted_host_list)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={"detail": "An unexpected server error occurred."})


app.include_router(auth.router, prefix=settings.api_v1_prefix)
app.include_router(competition.router, prefix=settings.api_v1_prefix)
app.include_router(competition.admin_router, prefix=settings.api_v1_prefix)
app.include_router(admin.router, prefix=settings.api_v1_prefix)
app.include_router(challenges.admin_router, prefix=settings.api_v1_prefix)
app.include_router(challenges.public_router, prefix=settings.api_v1_prefix)
app.include_router(participants.router, prefix=settings.api_v1_prefix)
app.include_router(submissions.router, prefix=settings.api_v1_prefix)
app.include_router(evaluations.judge_router, prefix=settings.api_v1_prefix)
app.include_router(evaluations.admin_eval_router, prefix=settings.api_v1_prefix)


@app.get("/", tags=["System"])
def root() -> dict:
    return {
        "name": settings.app_name,
        "tagline": "Investigate. Discover. Verify.",
        "version": settings.app_version,
        "api": settings.api_v1_prefix,
        "docs": "/docs",
        "health": "/health",
    }


@app.get("/health", tags=["System"])
def health():
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError:
        return JSONResponse(status_code=503, content={"status": "error", "database": "unavailable", "time": utcnow().isoformat()})
    return {"status": "ok", "database": "ok", "service": "photo-osint-arena", "time": utcnow().isoformat()}
