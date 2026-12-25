"""Server-authoritative competition timing and lifecycle."""
from __future__ import annotations

import math
from datetime import datetime, timedelta

from fastapi import HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database.base import as_utc, utcnow
from app.models import Challenge, ChallengeStatus, CompetitionSettings, CompetitionStatus, Role, User
from app.schemas.competition import CompetitionOut, CompetitionPublicStatus
from app.services.audit import log_audit

DEFAULT_COMPETITION_NAME = "PHOTO OSINT ARENA — Inter-College Competition"


def get_competition(db: Session, *, create_if_missing: bool = True) -> CompetitionSettings:
    comp = db.get(CompetitionSettings, 1)
    if comp is None and create_if_missing:
        comp = CompetitionSettings(
            id=1,
            name=DEFAULT_COMPETITION_NAME,
            description=(
                "An inter-college photo-based Open-Source Intelligence competition. "
                "Investigate each photograph, document your evidence and submit your findings."
            ),
            duration_minutes=120,
            max_participants=200,
            instructions=(
                "Investigate the photograph using only publicly available information. "
                "Record your answers, coordinates, evidence links and methodology for every submission."
            ),
            rules="",
            status=CompetitionStatus.DRAFT,
            participant_id_year=utcnow().year,
        )
        db.add(comp)
        db.commit()
        db.refresh(comp)
    if comp is None:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Competition settings are not initialised.")
    return comp


def remaining_seconds(comp: CompetitionSettings, now: datetime | None = None) -> int:
    now = now or utcnow()
    if comp.status == CompetitionStatus.LIVE and comp.ends_at is not None:
        delta = (as_utc(comp.ends_at) - now).total_seconds()
        return max(0, math.ceil(delta))
    if comp.status == CompetitionStatus.PAUSED and comp.ends_at is not None and comp.paused_at is not None:
        delta = (as_utc(comp.ends_at) - as_utc(comp.paused_at)).total_seconds()
        return max(0, math.ceil(delta))
    return 0


def sync_competition_state(db: Session, comp: CompetitionSettings) -> CompetitionSettings:
    """Complete a live competition automatically when the server-side deadline passes."""
    now = utcnow()
    if (
        comp.status == CompetitionStatus.LIVE
        and comp.ends_at is not None
        and as_utc(comp.ends_at) <= now
    ):
        comp.status = CompetitionStatus.COMPLETED
        comp.completed_at = as_utc(comp.ends_at)
        comp.paused_at = None
        db.commit()
        db.refresh(comp)
    return comp


def can_submit(comp: CompetitionSettings, now: datetime | None = None) -> bool:
    now = now or utcnow()
    return (
        comp.status == CompetitionStatus.LIVE
        and comp.ends_at is not None
        and as_utc(comp.ends_at) > now
    )


def published_challenge_count(db: Session) -> int:
    return int(
        db.execute(
            select(func.count()).select_from(Challenge).where(Challenge.status == ChallengeStatus.PUBLISHED)
        ).scalar_one()
    )


def to_competition_out(db: Session, comp: CompetitionSettings) -> CompetitionOut:
    now = utcnow()
    return CompetitionOut(
        id=comp.id,
        name=comp.name,
        description=comp.description,
        competition_date=comp.competition_date,
        scheduled_start_at=comp.scheduled_start_at,
        scheduled_end_at=comp.scheduled_end_at,
        duration_minutes=comp.duration_minutes,
        max_participants=comp.max_participants,
        instructions=comp.instructions,
        rules=comp.rules,
        status=comp.status,
        participant_id_year=comp.participant_id_year,
        results_visible=comp.results_visible,
        started_at=comp.started_at,
        ends_at=comp.ends_at,
        paused_at=comp.paused_at,
        completed_at=comp.completed_at,
        server_time=now,
        remaining_seconds=remaining_seconds(comp, now),
        timer_running=comp.status == CompetitionStatus.LIVE,
        can_submit=can_submit(comp, now),
        published_challenges_count=published_challenge_count(db),
    )


def to_public_status(db: Session, comp: CompetitionSettings) -> CompetitionPublicStatus:
    now = utcnow()
    return CompetitionPublicStatus(
        name=comp.name,
        status=comp.status,
        server_time=now,
        scheduled_start_at=comp.scheduled_start_at,
        scheduled_end_at=comp.scheduled_end_at,
        started_at=comp.started_at,
        ends_at=comp.ends_at,
        remaining_seconds=remaining_seconds(comp, now),
        timer_running=comp.status == CompetitionStatus.LIVE,
        can_submit=can_submit(comp, now),
    )


def start_competition(db: Session, comp: CompetitionSettings, actor: User, request: Request | None = None) -> CompetitionSettings:
    sync_competition_state(db, comp)
    if comp.status not in (CompetitionStatus.DRAFT, CompetitionStatus.READY):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Only a DRAFT or READY competition can be started. Current status: {comp.status.value.upper()}.",
        )
    now = utcnow()
    comp.status = CompetitionStatus.LIVE
    comp.started_at = now
    comp.ends_at = now + timedelta(minutes=comp.duration_minutes)
    comp.paused_at = None
    comp.completed_at = None
    comp.updated_at = now
    log_audit(
        db, actor, "COMPETITION_STARTED", "competition", comp.id,
        {"duration_minutes": comp.duration_minutes, "ends_at": comp.ends_at.isoformat()}, request,
    )
    db.commit()
    db.refresh(comp)
    return comp


def mark_ready(db: Session, comp: CompetitionSettings, actor: User, request: Request | None = None) -> CompetitionSettings:
    if comp.status != CompetitionStatus.DRAFT:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Only a DRAFT competition can be marked READY. Current status: {comp.status.value.upper()}.",
        )
    comp.status = CompetitionStatus.READY
    comp.updated_at = utcnow()
    log_audit(db, actor, "COMPETITION_MARKED_READY", "competition", comp.id, {}, request)
    db.commit()
    db.refresh(comp)
    return comp


def pause_competition(db: Session, comp: CompetitionSettings, actor: User, request: Request | None = None) -> CompetitionSettings:
    sync_competition_state(db, comp)
    if comp.status != CompetitionStatus.LIVE:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Only a LIVE competition can be paused. Current status: {comp.status.value.upper()}.",
        )
    now = utcnow()
    comp.paused_at = now
    comp.status = CompetitionStatus.PAUSED
    comp.updated_at = now
    log_audit(
        db, actor, "COMPETITION_PAUSED", "competition", comp.id,
        {"remaining_seconds": remaining_seconds(comp, now)}, request,
    )
    db.commit()
    db.refresh(comp)
    return comp


def resume_competition(db: Session, comp: CompetitionSettings, actor: User, request: Request | None = None) -> CompetitionSettings:
    if comp.status != CompetitionStatus.PAUSED:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Only a PAUSED competition can be resumed. Current status: {comp.status.value.upper()}.",
        )
    now = utcnow()
    if comp.paused_at is not None and comp.ends_at is not None:
        # Move the deadline forward by exactly the paused duration, so the remaining time continues.
        paused_for = now - as_utc(comp.paused_at)
        comp.ends_at = as_utc(comp.ends_at) + paused_for
    comp.paused_at = None
    comp.status = CompetitionStatus.LIVE
    comp.updated_at = now
    log_audit(
        db, actor, "COMPETITION_RESUMED", "competition", comp.id,
        {"remaining_seconds": remaining_seconds(comp, now), "ends_at": comp.ends_at.isoformat() if comp.ends_at else None},
        request,
    )
    db.commit()
    db.refresh(comp)
    sync_competition_state(db, comp)
    return comp


def end_competition(db: Session, comp: CompetitionSettings, actor: User, request: Request | None = None) -> CompetitionSettings:
    sync_competition_state(db, comp)
    if comp.status not in (CompetitionStatus.LIVE, CompetitionStatus.PAUSED):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Only a LIVE or PAUSED competition can be ended. Current status: {comp.status.value.upper()}.",
        )
    now = utcnow()
    comp.status = CompetitionStatus.COMPLETED
    comp.completed_at = now
    comp.paused_at = None
    comp.updated_at = now
    log_audit(db, actor, "COMPETITION_ENDED", "competition", comp.id, {}, request)
    db.commit()
    db.refresh(comp)
    return comp


def update_settings(
    db: Session, comp: CompetitionSettings, payload, actor: User, request: Request | None = None
) -> CompetitionSettings:
    data = payload.model_dump(exclude_unset=True)
    if comp.status not in (CompetitionStatus.DRAFT, CompetitionStatus.READY):
        for field in ("duration_minutes", "scheduled_start_at", "scheduled_end_at", "competition_date"):
            if field in data and data[field] != getattr(comp, field):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"'{field}' cannot be changed after the competition has started.",
                )
    if "max_participants" in data and data["max_participants"] is not None:
        participant_count = int(db.execute(select(func.count()).select_from(User).where(User.role == Role.PARTICIPANT)).scalar_one())
        if data["max_participants"] < participant_count:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Maximum participants cannot be lower than the {participant_count} accounts already created.",
            )
    for field, value in data.items():
        if value is not None or field in ("competition_date", "scheduled_start_at", "scheduled_end_at"):
            setattr(comp, field, value)
    comp.updated_at = utcnow()
    log_audit(db, actor, "COMPETITION_SETTINGS_UPDATED", "competition", comp.id, {"fields": sorted(data.keys())}, request)
    db.commit()
    db.refresh(comp)
    return comp
