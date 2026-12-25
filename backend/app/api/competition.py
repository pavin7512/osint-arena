"""Competition status, settings and lifecycle endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Request
from sqlalchemy.orm import Session

from app.core.dependencies import AdminDep, DbDep
from app.database.session import get_db
from app.schemas.competition import (
    CompetitionActionResponse,
    CompetitionOut,
    CompetitionPublicStatus,
    CompetitionSettingsUpdate,
)
from app.services import competition_service as svc
from app.database.session import SessionLocal

router = APIRouter(prefix="/competition", tags=["Competition"])
admin_router = APIRouter(prefix="/admin/competition", tags=["Admin · Competition"])


@router.get("/status", response_model=CompetitionPublicStatus)
def public_status(db: DbDep) -> CompetitionPublicStatus:
    comp = svc.get_competition(db)
    comp = svc.sync_competition_state(db, comp)
    return svc.to_public_status(db, comp)


@admin_router.get("/settings", response_model=CompetitionOut)
def get_settings(admin: AdminDep, db: DbDep) -> CompetitionOut:
    comp = svc.get_competition(db)
    comp = svc.sync_competition_state(db, comp)
    return svc.to_competition_out(db, comp)


@admin_router.patch("/settings", response_model=CompetitionOut)
def update_settings(payload: CompetitionSettingsUpdate, request: Request, admin: AdminDep, db: DbDep) -> CompetitionOut:
    comp = svc.get_competition(db)
    comp = svc.sync_competition_state(db, comp)
    comp = svc.update_settings(db, comp, payload, admin, request)
    return svc.to_competition_out(db, comp)


@admin_router.post("/ready", response_model=CompetitionActionResponse)
def mark_ready(request: Request, admin: AdminDep, db: DbDep) -> CompetitionActionResponse:
    comp = svc.get_competition(db)
    comp = svc.mark_ready(db, comp, admin, request)
    return CompetitionActionResponse(message="Competition marked as READY.", competition=svc.to_competition_out(db, comp))


@admin_router.post("/start", response_model=CompetitionActionResponse)
def start(request: Request, admin: AdminDep, db: DbDep) -> CompetitionActionResponse:
    comp = svc.get_competition(db)
    comp = svc.start_competition(db, comp, admin, request)
    return CompetitionActionResponse(
        message="Competition started. Published challenges are now available to participants.",
        competition=svc.to_competition_out(db, comp),
    )


@admin_router.post("/pause", response_model=CompetitionActionResponse)
def pause(request: Request, admin: AdminDep, db: DbDep) -> CompetitionActionResponse:
    comp = svc.get_competition(db)
    comp = svc.pause_competition(db, comp, admin, request)
    return CompetitionActionResponse(message="Competition paused. The countdown is frozen.", competition=svc.to_competition_out(db, comp))


@admin_router.post("/resume", response_model=CompetitionActionResponse)
def resume(request: Request, admin: AdminDep, db: DbDep) -> CompetitionActionResponse:
    comp = svc.get_competition(db)
    comp = svc.resume_competition(db, comp, admin, request)
    return CompetitionActionResponse(message="Competition resumed. The countdown continues.", competition=svc.to_competition_out(db, comp))


@admin_router.post("/end", response_model=CompetitionActionResponse)
def end(request: Request, admin: AdminDep, db: DbDep) -> CompetitionActionResponse:
    comp = svc.get_competition(db)
    comp = svc.end_competition(db, comp, admin, request)
    return CompetitionActionResponse(
        message="Competition ended. New submissions are now closed.",
        competition=svc.to_competition_out(db, comp),
    )
