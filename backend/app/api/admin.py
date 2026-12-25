"""Administrator endpoints: accounts, dashboard, leaderboard, reports, audit and settings."""
from __future__ import annotations

import csv
import io
import logging
import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import joinedload, selectinload

from app.core.dependencies import AdminDep, DbDep
from app.database.base import as_utc, utcnow
from app.models import (
    Answer,
    AuditLog,
    Challenge,
    ChallengeScore,
    ChallengeStatus,
    Evaluation,
    EvaluationStatus,
    Judge,
    Participant,
    Role,
    Submission,
    SubmissionStatus,
    User,
)
from app.schemas.admin import (
    AdminSubmissionDetail,
    AdminSubmissionListResponse,
    AdminSubmissionSummary,
    AuditLogListResponse,
    AuditLogOut,
    ChallengeReportItem,
    DashboardResponse,
    JudgeCreate,
    JudgeCreateResponse,
    JudgeListResponse,
    JudgeOut,
    JudgeUpdate,
    LeaderboardEntry,
    LeaderboardResponse,
    ParticipantCreate,
    ParticipantCreateResponse,
    ParticipantListResponse,
    ParticipantOut,
    ParticipantUpdate,
    PlatformSettingsOut,
    PlatformSettingsUpdate,
    ReportsResponse,
    ResetPasswordResponse,
    ScoreBucket,
)
from app.schemas.evaluation import EvaluationOut
from app.schemas.submission import AnswerReviewOut, EvidenceOut
from app.services import competition_service
from app.services.audit import log_audit
from app.services.auth_service import (
    create_judge_account,
    create_participant_account,
    reset_user_password,
)
from app.services.scoring_service import (
    fetch_leaderboard_rows,
    serialise_leaderboard_row,
    sort_leaderboard_rows,
)
from app.services.storage_service import StorageError, storage_service

logger = logging.getLogger("photo_osint_arena.admin")
router = APIRouter(prefix="/admin", tags=["Admin"])


# ---------------------------------------------------------------------------
# Serialisation helpers
# ---------------------------------------------------------------------------
def _participant_out(participant: Participant, submission_count: int = 0) -> ParticipantOut:
    user = participant.user
    return ParticipantOut(
        id=participant.id,
        participant_code=participant.participant_code,
        full_name=user.full_name,
        email=user.email,
        username=user.username,
        college=participant.college,
        department=participant.department,
        year_of_study=participant.year_of_study,
        phone=participant.phone,
        is_active=user.is_active,
        must_change_password=user.must_change_password,
        submission_count=submission_count,
        created_at=participant.created_at,
        updated_at=participant.updated_at,
    )


def _judge_out(judge: Judge, completed: int = 0) -> JudgeOut:
    user = judge.user
    return JudgeOut(
        id=judge.id,
        full_name=user.full_name,
        email=user.email,
        username=user.username,
        designation=judge.designation,
        organization=judge.organization,
        is_active=user.is_active,
        must_change_password=user.must_change_password,
        completed_evaluations=completed,
        created_at=judge.created_at,
        updated_at=judge.updated_at,
    )


def _participant_counts(db, ids: list[uuid.UUID]) -> dict:
    if not ids:
        return {}
    return dict(
        db.execute(
            select(Submission.participant_id, func.count(Submission.id))
            .where(Submission.participant_id.in_(ids))
            .group_by(Submission.participant_id)
        ).all()
    )


def _judge_completed_counts(db, ids: list[uuid.UUID]) -> dict:
    if not ids:
        return {}
    return dict(
        db.execute(
            select(Evaluation.judge_id, func.count(Evaluation.id))
            .where(Evaluation.judge_id.in_(ids), Evaluation.status == EvaluationStatus.COMPLETED)
            .group_by(Evaluation.judge_id)
        ).all()
    )


def _safe_challenge_image_url(challenge: Challenge) -> str | None:
    try:
        return storage_service.create_signed_image_url(challenge.id, challenge.image_path)
    except StorageError as exc:
        logger.error("Could not sign image URL for challenge %s: %s", challenge.id, exc)
        return None


def _admin_submission_summary(submission: Submission) -> AdminSubmissionSummary:
    evaluations = sorted(submission.evaluations, key=lambda item: item.created_at)
    completed = [ev for ev in evaluations if ev.status == EvaluationStatus.COMPLETED]
    final = submission.final_evaluation
    final_score = (
        float(final.total_score)
        if final is not None and submission.status == SubmissionStatus.EVALUATED
        else None
    )
    participant = submission.participant
    return AdminSubmissionSummary(
        id=submission.id,
        participant_id=submission.participant_id,
        participant_code=participant.participant_code,
        participant_name=participant.user.full_name if participant.user else "",
        college=participant.college,
        challenge_id=submission.challenge_id,
        challenge_title=submission.challenge.title if submission.challenge else "",
        attempt_number=submission.attempt_number,
        status=submission.status,
        submitted_at=submission.submitted_at,
        evaluation_count=len(evaluations),
        completed_evaluation_count=len(completed),
        finalized_evaluation_id=submission.final_evaluation_id,
        final_score=final_score,
        is_suspicious=any(ev.is_suspicious for ev in evaluations),
        finalized_at=submission.finalized_at,
    )


def _submission_load_options(include_questions: bool = False):
    challenge_option = joinedload(Submission.challenge)
    if include_questions:
        challenge_option = challenge_option.selectinload(Challenge.questions)
    return (
        joinedload(Submission.participant).joinedload(Participant.user),
        challenge_option,
        selectinload(Submission.evaluations).joinedload(Evaluation.judge).joinedload(Judge.user),
        joinedload(Submission.final_evaluation),
    )


# ---------------------------------------------------------------------------
# Participants
# ---------------------------------------------------------------------------
@router.post("/participants", response_model=ParticipantCreateResponse, status_code=status.HTTP_201_CREATED)
def create_participant(payload: ParticipantCreate, request: Request, admin: AdminDep, db: DbDep) -> ParticipantCreateResponse:
    participant, temp_password = create_participant_account(db, payload, admin, request)
    message = (
        "Participant created. Copy the temporary password now; it is shown only once."
        if temp_password
        else "Participant created with the password you supplied. The participant must change it on first login."
    )
    return ParticipantCreateResponse(participant=_participant_out(participant, 0), temporary_password=temp_password, message=message)


@router.get("/participants", response_model=ParticipantListResponse)
def list_participants(
    admin: AdminDep,
    db: DbDep,
    search: str | None = Query(default=None, max_length=120),
    is_active: bool | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
) -> ParticipantListResponse:
    query = select(Participant).join(User, Participant.user_id == User.id).options(joinedload(Participant.user))
    count_query = select(func.count(Participant.id)).join(User, Participant.user_id == User.id)
    filters = []
    if search and search.strip():
        term = f"%{search.strip()}%"
        filters.append(
            or_(
                Participant.participant_code.ilike(term),
                Participant.college.ilike(term),
                User.full_name.ilike(term),
                User.email.ilike(term),
                User.username.ilike(term),
            )
        )
    if is_active is not None:
        filters.append(User.is_active.is_(is_active))
    if filters:
        query = query.where(*filters)
        count_query = count_query.where(*filters)
    total = int(db.execute(count_query).scalar_one())
    participants = db.execute(
        query.order_by(Participant.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
    ).scalars().all()
    counts = _participant_counts(db, [p.id for p in participants])
    return ParticipantListResponse(
        items=[_participant_out(p, int(counts.get(p.id, 0))) for p in participants],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.patch("/participants/{participant_id}", response_model=ParticipantOut)
def update_participant(
    participant_id: uuid.UUID, payload: ParticipantUpdate, request: Request, admin: AdminDep, db: DbDep
) -> ParticipantOut:
    participant = db.execute(
        select(Participant).options(joinedload(Participant.user)).where(Participant.id == participant_id)
    ).scalars().first()
    if participant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Participant not found.")
    user = participant.user
    data = payload.model_dump(exclude_unset=True)
    for required_field in ("full_name", "email", "username", "college", "is_active"):
        if required_field in data and data[required_field] is None:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"'{required_field}' cannot be null.")

    new_email = data.get("email", user.email)
    new_username = data.get("username", user.username)
    if new_email != user.email or new_username != user.username:
        conflict = db.execute(
            select(User).where(
                User.id != user.id,
                or_(func.lower(User.email) == new_email.lower(), func.lower(User.username) == new_username.lower()),
            )
        ).scalars().first()
        if conflict is not None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="An account with this email address or username already exists.")

    changed: list[str] = []
    for field in ("full_name", "email", "username"):
        if field in data and getattr(user, field) != data[field]:
            setattr(user, field, data[field])
            changed.append(field)
    for field in ("college", "department", "year_of_study", "phone"):
        if field in data and getattr(participant, field) != data[field]:
            setattr(participant, field, data[field])
            changed.append(field)
    active_changed = False
    if "is_active" in data and data["is_active"] != user.is_active:
        user.is_active = data["is_active"]
        active_changed = True
        changed.append("is_active")
        if not user.is_active:
            # End all active sessions immediately when the account is disabled.
            user.token_version += 1
    participant.updated_at = utcnow()
    log_audit(
        db, admin, "PARTICIPANT_UPDATED", "participant", participant.id,
        {"participant_code": participant.participant_code, "fields": sorted(changed), "is_active": user.is_active},
        request,
    )
    db.commit()
    db.refresh(participant)
    db.refresh(user)
    submission_total = int(
        db.execute(select(func.count(Submission.id)).where(Submission.participant_id == participant.id)).scalar_one()
    )
    return _participant_out(participant, submission_total)


@router.post("/participants/{participant_id}/reset-password", response_model=ResetPasswordResponse)
def reset_participant_password(participant_id: uuid.UUID, request: Request, admin: AdminDep, db: DbDep) -> ResetPasswordResponse:
    participant = db.get(Participant, participant_id)
    if participant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Participant not found.")
    temp = reset_user_password(db, participant.user, admin, request)
    return ResetPasswordResponse(
        temporary_password=temp,
        message="Temporary password generated. The participant must change it on next login; existing sessions are ended.",
    )


# ---------------------------------------------------------------------------
# Judges
# ---------------------------------------------------------------------------
@router.post("/judges", response_model=JudgeCreateResponse, status_code=status.HTTP_201_CREATED)
def create_judge(payload: JudgeCreate, request: Request, admin: AdminDep, db: DbDep) -> JudgeCreateResponse:
    judge, temp_password = create_judge_account(db, payload, admin, request)
    message = (
        "Judge account created. Copy the temporary password now; it is shown only once."
        if temp_password
        else "Judge account created with the password you supplied. The judge must change it on first login."
    )
    return JudgeCreateResponse(judge=_judge_out(judge, 0), temporary_password=temp_password, message=message)


@router.get("/judges", response_model=JudgeListResponse)
def list_judges(
    admin: AdminDep,
    db: DbDep,
    search: str | None = Query(default=None, max_length=120),
    is_active: bool | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
) -> JudgeListResponse:
    query = select(Judge).join(User, Judge.user_id == User.id).options(joinedload(Judge.user))
    count_query = select(func.count(Judge.id)).join(User, Judge.user_id == User.id)
    filters = []
    if search and search.strip():
        term = f"%{search.strip()}%"
        filters.append(
            or_(
                User.full_name.ilike(term),
                User.email.ilike(term),
                User.username.ilike(term),
                Judge.organization.ilike(term),
                Judge.designation.ilike(term),
            )
        )
    if is_active is not None:
        filters.append(User.is_active.is_(is_active))
    if filters:
        query = query.where(*filters)
        count_query = count_query.where(*filters)
    total = int(db.execute(count_query).scalar_one())
    judges = db.execute(
        query.order_by(Judge.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
    ).scalars().all()
    counts = _judge_completed_counts(db, [j.id for j in judges])
    return JudgeListResponse(
        items=[_judge_out(j, int(counts.get(j.id, 0))) for j in judges],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.patch("/judges/{judge_id}", response_model=JudgeOut)
def update_judge(judge_id: uuid.UUID, payload: JudgeUpdate, request: Request, admin: AdminDep, db: DbDep) -> JudgeOut:
    judge = db.execute(select(Judge).options(joinedload(Judge.user)).where(Judge.id == judge_id)).scalars().first()
    if judge is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Judge not found.")
    user = judge.user
    data = payload.model_dump(exclude_unset=True)
    for required_field in ("full_name", "email", "username", "is_active"):
        if required_field in data and data[required_field] is None:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"'{required_field}' cannot be null.")
    new_email = data.get("email", user.email)
    new_username = data.get("username", user.username)
    if new_email != user.email or new_username != user.username:
        conflict = db.execute(
            select(User).where(
                User.id != user.id,
                or_(func.lower(User.email) == new_email.lower(), func.lower(User.username) == new_username.lower()),
            )
        ).scalars().first()
        if conflict is not None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="An account with this email address or username already exists.")
    changed: list[str] = []
    for field in ("full_name", "email", "username"):
        if field in data and getattr(user, field) != data[field]:
            setattr(user, field, data[field])
            changed.append(field)
    for field in ("designation", "organization"):
        if field in data and getattr(judge, field) != data[field]:
            setattr(judge, field, data[field])
            changed.append(field)
    if "is_active" in data and data["is_active"] != user.is_active:
        user.is_active = data["is_active"]
        changed.append("is_active")
        if not user.is_active:
            user.token_version += 1
    judge.updated_at = utcnow()
    log_audit(
        db, admin, "JUDGE_UPDATED", "judge", judge.id,
        {"fields": sorted(changed), "is_active": user.is_active}, request,
    )
    db.commit()
    db.refresh(judge)
    db.refresh(user)
    completed = int(
        db.execute(
            select(func.count(Evaluation.id)).where(Evaluation.judge_id == judge.id, Evaluation.status == EvaluationStatus.COMPLETED)
        ).scalar_one()
    )
    return _judge_out(judge, completed)


@router.post("/judges/{judge_id}/reset-password", response_model=ResetPasswordResponse)
def reset_judge_password(judge_id: uuid.UUID, request: Request, admin: AdminDep, db: DbDep) -> ResetPasswordResponse:
    judge = db.get(Judge, judge_id)
    if judge is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Judge not found.")
    temp = reset_user_password(db, judge.user, admin, request)
    return ResetPasswordResponse(
        temporary_password=temp,
        message="Temporary password generated. The judge must change it on next login; existing sessions are ended.",
    )


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------
@router.get("/dashboard", response_model=DashboardResponse)
def dashboard(admin: AdminDep, db: DbDep) -> DashboardResponse:
    comp = competition_service.get_competition(db)
    comp = competition_service.sync_competition_state(db, comp)

    total_participants = int(
        db.execute(
            select(func.count(Participant.id)).join(User, Participant.user_id == User.id).where(User.role == Role.PARTICIPANT)
        ).scalar_one()
    )
    active_participants = int(
        db.execute(
            select(func.count(Participant.id))
            .join(User, Participant.user_id == User.id)
            .where(User.role == Role.PARTICIPANT, User.is_active.is_(True))
        ).scalar_one()
    )
    total_judges = int(
        db.execute(select(func.count(Judge.id)).join(User, Judge.user_id == User.id).where(User.role == Role.JUDGE)).scalar_one()
    )
    active_judges = int(
        db.execute(
            select(func.count(Judge.id))
            .join(User, Judge.user_id == User.id)
            .where(User.role == Role.JUDGE, User.is_active.is_(True))
        ).scalar_one()
    )
    total_challenges = int(db.execute(select(func.count(Challenge.id))).scalar_one())
    published_challenges = int(
        db.execute(select(func.count(Challenge.id)).where(Challenge.status == ChallengeStatus.PUBLISHED)).scalar_one()
    )
    total_submissions = int(db.execute(select(func.count(Submission.id))).scalar_one())
    status_counts = dict(db.execute(select(Submission.status, func.count(Submission.id)).group_by(Submission.status)).all())
    pending = int(status_counts.get(SubmissionStatus.SUBMITTED, 0)) + int(status_counts.get(SubmissionStatus.UNDER_REVIEW, 0))
    suspicious = int(
        db.execute(select(func.count(Evaluation.id)).where(Evaluation.is_suspicious.is_(True), Evaluation.status == EvaluationStatus.COMPLETED)).scalar_one()
    )
    recent = db.execute(
        select(Submission).options(*_submission_load_options()).order_by(Submission.submitted_at.desc()).limit(8)
    ).scalars().all()
    return DashboardResponse(
        total_participants=total_participants,
        active_participants=active_participants,
        total_judges=total_judges,
        active_judges=active_judges,
        total_challenges=total_challenges,
        published_challenges=published_challenges,
        total_submissions=total_submissions,
        pending_evaluations=pending,
        completed_evaluations=int(status_counts.get(SubmissionStatus.EVALUATED, 0)),
        rejected_submissions=int(status_counts.get(SubmissionStatus.REJECTED, 0)),
        suspicious_evaluations=suspicious,
        competition=competition_service.to_competition_out(db, comp),
        recent_submissions=[_admin_submission_summary(sub) for sub in recent],
    )


# ---------------------------------------------------------------------------
# Submissions and evaluation management
# ---------------------------------------------------------------------------
@router.get("/submissions", response_model=AdminSubmissionListResponse)
def list_submissions(
    admin: AdminDep,
    db: DbDep,
    search: str | None = Query(default=None, max_length=120),
    status_filter: SubmissionStatus | None = Query(default=None, alias="status"),
    challenge_id: uuid.UUID | None = Query(default=None),
    participant_id: uuid.UUID | None = Query(default=None),
    has_evaluations: bool | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
) -> AdminSubmissionListResponse:
    query = select(Submission).options(*_submission_load_options()).join(Participant, Submission.participant_id == Participant.id).join(User, Participant.user_id == User.id).join(Challenge, Submission.challenge_id == Challenge.id)
    count_query = select(func.count(Submission.id)).join(Participant, Submission.participant_id == Participant.id).join(User, Participant.user_id == User.id).join(Challenge, Submission.challenge_id == Challenge.id)
    filters = []
    if search and search.strip():
        term = f"%{search.strip()}%"
        filters.append(
            or_(
                Participant.participant_code.ilike(term),
                User.full_name.ilike(term),
                Challenge.title.ilike(term),
            )
        )
    if status_filter is not None:
        filters.append(Submission.status == status_filter)
    if challenge_id is not None:
        filters.append(Submission.challenge_id == challenge_id)
    if participant_id is not None:
        filters.append(Submission.participant_id == participant_id)
    if has_evaluations is True:
        filters.append(Submission.evaluations.any())
    elif has_evaluations is False:
        filters.append(~Submission.evaluations.any())
    if filters:
        query = query.where(*filters)
        count_query = count_query.where(*filters)
    total = int(db.execute(count_query).scalar_one())
    submissions = db.execute(
        query.order_by(Submission.submitted_at.desc()).offset((page - 1) * page_size).limit(page_size)
    ).scalars().all()
    return AdminSubmissionListResponse(
        items=[_admin_submission_summary(sub) for sub in submissions], total=total, page=page, page_size=page_size
    )


@router.get("/submissions/{submission_id}", response_model=AdminSubmissionDetail)
def get_submission(submission_id: uuid.UUID, admin: AdminDep, db: DbDep) -> AdminSubmissionDetail:
    submission = db.execute(
        select(Submission)
        .options(
            *_submission_load_options(include_questions=True),
            selectinload(Submission.answers).joinedload(Answer.question),
            selectinload(Submission.evidence),
        )
        .where(Submission.id == submission_id)
    ).scalars().first()
    if submission is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Submission not found.")
    return _admin_submission_detail(submission)


def _admin_submission_detail(submission: Submission) -> AdminSubmissionDetail:
    answers_by_question = {answer.question_id: answer for answer in submission.answers}
    answers_out: list[AnswerReviewOut] = []
    for question in sorted(submission.challenge.questions, key=lambda q: q.order_index):
        answer = answers_by_question.get(question.id)
        answers_out.append(
            AnswerReviewOut(
                id=answer.id if answer else question.id,
                question_id=question.id,
                question_prompt=question.prompt,
                answer_text=answer.answer_text if answer else "",
                question_type=question.question_type.value,
                official_answer=question.official_answer,
            )
        )
    evaluations = sorted(submission.evaluations, key=lambda item: item.created_at)
    evaluations_out = [
        EvaluationOut(
            id=ev.id,
            submission_id=ev.submission_id,
            judge_id=ev.judge_id,
            judge_name=ev.judge.user.full_name if ev.judge and ev.judge.user else "Judge",
            criteria_scores={k: float(v) for k, v in (ev.criteria_scores or {}).items()},
            total_score=float(ev.total_score),
            comments=ev.comments,
            status=ev.status,
            is_suspicious=ev.is_suspicious,
            suspicious_reason=ev.suspicious_reason,
            is_final=submission.final_evaluation_id == ev.id,
            created_at=ev.created_at,
            updated_at=ev.updated_at,
        )
        for ev in evaluations
    ]
    participant = submission.participant
    return AdminSubmissionDetail(
        id=submission.id,
        participant_id=submission.participant_id,
        participant_code=participant.participant_code,
        participant_name=participant.user.full_name if participant.user else "",
        college=participant.college,
        challenge_id=submission.challenge_id,
        challenge_title=submission.challenge.title,
        attempt_number=submission.attempt_number,
        status=submission.status,
        submitted_at=submission.submitted_at,
        latitude=float(submission.latitude) if submission.latitude is not None else None,
        longitude=float(submission.longitude) if submission.longitude is not None else None,
        methodology=submission.methodology,
        answers=answers_out,
        evidence=[
            EvidenceOut(
                id=ev.id, source_url=ev.source_url, source_description=ev.source_description,
                question_id=ev.question_id, notes=ev.notes,
            )
            for ev in submission.evidence
        ],
        image_url=_safe_challenge_image_url(submission.challenge),
        official_answer_key=submission.challenge.official_answer_key,
        evaluation_criteria=list(submission.challenge.evaluation_criteria or []),
        max_marks=submission.challenge.max_marks,
        evaluations=evaluations_out,
        finalized_evaluation_id=submission.final_evaluation_id,
        finalized_at=submission.finalized_at,
        rejected_reason=submission.rejected_reason,
    )


# ---------------------------------------------------------------------------
# Private leaderboard
# ---------------------------------------------------------------------------
def _filtered_leaderboard_rows(db, search: str | None, college: str | None) -> dict:
    data = fetch_leaderboard_rows(db)
    rows = data["rows"]
    if search and search.strip():
        term = search.strip().lower()
        rows = [
            row for row in rows
            if term in row["participant_code"].lower() or term in row["participant_name"].lower() or term in row["college"].lower()
        ]
    if college and college.strip():
        term = college.strip().lower()
        rows = [row for row in rows if term in row["college"].lower()]
    data["rows"] = rows
    return data


@router.get("/leaderboard", response_model=LeaderboardResponse)
def leaderboard(
    admin: AdminDep,
    db: DbDep,
    search: str | None = Query(default=None, max_length=120),
    college: str | None = Query(default=None, max_length=180),
    sort: str = Query(default="rank"),
    order: Literal["asc", "desc"] = Query(default="asc"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
) -> LeaderboardResponse:
    comp = competition_service.get_competition(db)
    competition_service.sync_competition_state(db, comp)
    data = _filtered_leaderboard_rows(db, search, college)
    sorted_rows = sort_leaderboard_rows(data["rows"], sort, order)
    total = len(sorted_rows)
    page_rows = sorted_rows[(page - 1) * page_size : page * page_size]
    return LeaderboardResponse(
        entries=[LeaderboardEntry(**serialise_leaderboard_row(row)) for row in page_rows],
        total=total,
        page=page,
        page_size=page_size,
        max_available=float(data["max_available"]),
        total_published_challenges=data["total_published_challenges"],
        generated_at=data["generated_at"],
    )


def _csv_response(filename: str, rows: list[list]) -> StreamingResponse:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    for row in rows:
        writer.writerow(row)
    output = ("\ufeff" + buffer.getvalue()).encode("utf-8")
    return StreamingResponse(
        iter([output]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _stamp() -> str:
    return utcnow().strftime("%Y%m%d-%H%M%S")


@router.get("/leaderboard/export")
def export_leaderboard(
    admin: AdminDep,
    db: DbDep,
    request: Request,
    search: str | None = Query(default=None, max_length=120),
    college: str | None = Query(default=None, max_length=180),
    sort: str = Query(default="rank"),
    order: Literal["asc", "desc"] = Query(default="asc"),
):
    data = _filtered_leaderboard_rows(db, search, college)
    rows = sort_leaderboard_rows(data["rows"], sort, order)
    csv_rows = [[
        "Rank", "Participant ID", "Participant Name", "College", "Total Score", "Maximum Available Marks",
        "Percentage", "Challenges Completed", "Evaluation Status", "Last Submission Time", "Evidence Score",
        "Geographical Accuracy Score",
    ]]
    for row in rows:
        csv_rows.append([
            row["rank"], row["participant_code"], row["participant_name"], row["college"],
            f"{row['total_score']:.2f}", f"{row['max_available']:.2f}", f"{row['percentage']:.2f}",
            row["challenges_completed"], row["evaluation_status"],
            as_utc(row["last_submission_at"]).isoformat() if row["last_submission_at"] else "",
            f"{row['evidence_score']:.2f}", f"{row['geo_accuracy_score']:.2f}",
        ])
    log_audit(db, admin, "LEADERBOARD_EXPORTED", "leaderboard", None, {"rows": len(rows)}, request)
    db.commit()
    return _csv_response(f"photo-osint-leaderboard-{_stamp()}.csv", csv_rows)


@router.get("/reports/export")
def export_report(
    admin: AdminDep,
    db: DbDep,
    request: Request,
    report_type: Literal["leaderboard", "submissions", "scores"] = Query(default="leaderboard", alias="type"),
):
    stamp = _stamp()
    if report_type == "leaderboard":
        data = fetch_leaderboard_rows(db)
        csv_rows = [[
            "Rank", "Participant ID", "Participant Name", "College", "Total Score", "Maximum Available Marks",
            "Percentage", "Challenges Completed", "Evaluation Status", "Last Submission Time",
        ]]
        for row in data["rows"]:
            serialised = serialise_leaderboard_row(row)
            csv_rows.append([
                serialised["rank"], serialised["participant_code"], serialised["participant_name"], serialised["college"],
                f"{serialised['total_score']:.2f}", f"{serialised['max_available']:.2f}", f"{serialised['percentage']:.2f}",
                serialised["challenges_completed"], serialised["evaluation_status"],
                as_utc(serialised["last_submission_at"]).isoformat() if serialised["last_submission_at"] else "",
            ])
        filename = f"photo-osint-results-{stamp}.csv"
    elif report_type == "submissions":
        submissions = db.execute(
            select(Submission).options(*_submission_load_options()).order_by(Submission.submitted_at.desc())
        ).scalars().all()
        csv_rows = [[
            "Submission ID", "Participant ID", "Participant Name", "College", "Challenge", "Attempt", "Status",
            "Submitted At", "Final Score", "Maximum Marks", "Finalized At", "Evaluations", "Suspicious Flag",
        ]]
        for sub in submissions:
            summary = _admin_submission_summary(sub)
            csv_rows.append([
                sub.id, summary.participant_code, summary.participant_name, summary.college, summary.challenge_title,
                summary.attempt_number, summary.status.value, as_utc(sub.submitted_at).isoformat(),
                "" if summary.final_score is None else f"{summary.final_score:.2f}", sub.challenge.max_marks,
                as_utc(sub.finalized_at).isoformat() if sub.finalized_at else "", summary.evaluation_count,
                "yes" if summary.is_suspicious else "no",
            ])
        filename = f"photo-osint-submissions-{stamp}.csv"
    else:
        scores = db.execute(
            select(ChallengeScore)
            .options(
                joinedload(ChallengeScore.participant).joinedload(Participant.user),
                joinedload(ChallengeScore.challenge),
            )
            .order_by(ChallengeScore.score.desc())
        ).scalars().all()
        csv_rows = [[
            "Participant ID", "Participant Name", "College", "Challenge", "Best Score", "Maximum Marks",
            "Percentage", "Evidence Score", "Geographical Accuracy Score", "Updated At",
        ]]
        for score in scores:
            csv_rows.append([
                score.participant.participant_code,
                score.participant.user.full_name if score.participant.user else "",
                score.participant.college, score.challenge.title if score.challenge else "",
                f"{float(score.score):.2f}", score.max_marks, f"{float(score.percentage):.2f}",
                f"{float(score.evidence_score):.2f}", f"{float(score.geo_accuracy_score):.2f}",
                as_utc(score.updated_at).isoformat(),
            ])
        filename = f"photo-osint-challenge-scores-{stamp}.csv"
    log_audit(db, admin, "REPORT_EXPORTED", "report", report_type, {"type": report_type, "rows": len(csv_rows) - 1}, request)
    db.commit()
    return _csv_response(filename, csv_rows)


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------
@router.get("/reports", response_model=ReportsResponse)
def reports(admin: AdminDep, db: DbDep) -> ReportsResponse:
    comp = competition_service.get_competition(db)
    comp = competition_service.sync_competition_state(db, comp)

    registered = int(db.execute(select(func.count(Participant.id))).scalar_one())
    with_submissions = int(db.execute(select(func.count(func.distinct(Submission.participant_id)))).scalar_one())
    status_counts = dict(db.execute(select(Submission.status, func.count(Submission.id)).group_by(Submission.status)).all())
    total_submissions = sum(int(value) for value in status_counts.values())
    evaluated = int(status_counts.get(SubmissionStatus.EVALUATED, 0))
    rejected = int(status_counts.get(SubmissionStatus.REJECTED, 0))
    pending = total_submissions - evaluated - rejected

    total_evaluations = int(db.execute(select(func.count(Evaluation.id))).scalar_one())
    completed_evaluations = int(
        db.execute(select(func.count(Evaluation.id)).where(Evaluation.status == EvaluationStatus.COMPLETED)).scalar_one()
    )

    challenges = db.execute(select(Challenge).order_by(Challenge.created_at.desc())).scalars().all()
    sub_stats = {
        row[0]: row
        for row in db.execute(
            select(
                Submission.challenge_id,
                func.count(Submission.id),
                func.count(func.distinct(Submission.participant_id)),
                func.coalesce(func.sum(case((Submission.status == SubmissionStatus.EVALUATED, 1), else_=0)), 0),
            ).group_by(Submission.challenge_id)
        ).all()
    }
    score_stats = {
        row[0]: row
        for row in db.execute(
            select(ChallengeScore.challenge_id, func.avg(ChallengeScore.score), func.max(ChallengeScore.score)).group_by(ChallengeScore.challenge_id)
        ).all()
    }
    challenge_items: list[ChallengeReportItem] = []
    for challenge in challenges:
        stat = sub_stats.get(challenge.id)
        score_stat = score_stats.get(challenge.id)
        challenge_items.append(
            ChallengeReportItem(
                challenge_id=challenge.id,
                title=challenge.title,
                status=challenge.status.value,
                difficulty=challenge.difficulty,
                category=challenge.category.value,
                max_marks=challenge.max_marks,
                submissions=int(stat[1]) if stat else 0,
                participants_attempted=int(stat[2]) if stat else 0,
                finalized_submissions=int(stat[3]) if stat else 0,
                average_score=float(score_stat[1]) if score_stat and score_stat[1] is not None else None,
                highest_score=float(score_stat[2]) if score_stat and score_stat[2] is not None else None,
            )
        )

    leaderboard_data = fetch_leaderboard_rows(db)
    buckets = [("0%", 0), ("1–25%", 0), ("26–50%", 0), ("51–75%", 0), ("76–90%", 0), ("91–100%", 0)]
    bucket_counts = {label: 0 for label, _ in buckets}
    for row in leaderboard_data["rows"]:
        pct = float(row["percentage"])
        if pct <= 0:
            bucket_counts["0%"] += 1
        elif pct <= 25:
            bucket_counts["1–25%"] += 1
        elif pct <= 50:
            bucket_counts["26–50%"] += 1
        elif pct <= 75:
            bucket_counts["51–75%"] += 1
        elif pct <= 90:
            bucket_counts["76–90%"] += 1
        else:
            bucket_counts["91–100%"] += 1

    return ReportsResponse(
        competition=competition_service.to_competition_out(db, comp),
        participants_registered=registered,
        participants_with_submissions=with_submissions,
        participation_rate=round((with_submissions / registered) * 100, 2) if registered else 0.0,
        total_submissions=total_submissions,
        pending_submissions=pending,
        evaluated_submissions=evaluated,
        rejected_submissions=rejected,
        evaluation_completion_rate=round((evaluated / total_submissions) * 100, 2) if total_submissions else 0.0,
        total_evaluations=total_evaluations,
        completed_evaluations=completed_evaluations,
        challenges=challenge_items,
        score_distribution=[ScoreBucket(label=label, count=bucket_counts[label]) for label, _ in buckets],
        generated_at=utcnow(),
    )


# ---------------------------------------------------------------------------
# Audit logs
# ---------------------------------------------------------------------------
@router.get("/audit-logs", response_model=AuditLogListResponse)
def audit_logs(
    admin: AdminDep,
    db: DbDep,
    action: str | None = Query(default=None, max_length=80),
    search: str | None = Query(default=None, max_length=120),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
) -> AuditLogListResponse:
    query = select(AuditLog)
    count_query = select(func.count(AuditLog.id))
    filters = []
    if action and action.strip():
        filters.append(AuditLog.action == action.strip())
    if search and search.strip():
        term = f"%{search.strip()}%"
        filters.append(or_(AuditLog.entity_type.ilike(term), AuditLog.entity_id.ilike(term), AuditLog.action.ilike(term)))
    if filters:
        query = query.where(*filters)
        count_query = count_query.where(*filters)
    total = int(db.execute(count_query).scalar_one())
    logs = db.execute(
        query.order_by(AuditLog.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
    ).scalars().all()
    actions = [row[0] for row in db.execute(select(AuditLog.action).distinct().order_by(AuditLog.action)).all()]
    actor_ids = {log.actor_user_id for log in logs if log.actor_user_id}
    actor_names: dict = {}
    if actor_ids:
        actor_names = dict(db.execute(select(User.id, User.full_name).where(User.id.in_(actor_ids))).all())
    return AuditLogListResponse(
        items=[
            AuditLogOut(
                id=log.id,
                actor_user_id=log.actor_user_id,
                actor_name=actor_names.get(log.actor_user_id),
                actor_role=log.actor_role,
                action=log.action,
                entity_type=log.entity_type,
                entity_id=log.entity_id,
                details=log.details or {},
                ip_address=log.ip_address,
                created_at=log.created_at,
            )
            for log in logs
        ],
        total=total,
        page=page,
        page_size=page_size,
        actions=actions,
    )


# ---------------------------------------------------------------------------
# Platform settings
# ---------------------------------------------------------------------------
@router.get("/settings", response_model=PlatformSettingsOut)
def get_platform_settings(admin: AdminDep, db: DbDep) -> PlatformSettingsOut:
    comp = competition_service.get_competition(db)
    return PlatformSettingsOut(
        participant_id_year=comp.participant_id_year,
        results_visible=comp.results_visible,
        admin_name=admin.full_name,
        admin_email=admin.email,
        admin_username=admin.username,
    )


@router.patch("/settings", response_model=PlatformSettingsOut)
def update_platform_settings(payload: PlatformSettingsUpdate, request: Request, admin: AdminDep, db: DbDep) -> PlatformSettingsOut:
    comp = competition_service.get_competition(db)
    data = payload.model_dump(exclude_unset=True)
    for field, value in data.items():
        if value is not None:
            setattr(comp, field, value)
    comp.updated_at = utcnow()
    log_audit(db, admin, "PLATFORM_SETTINGS_UPDATED", "competition", comp.id, {"fields": sorted(data.keys())}, request)
    db.commit()
    db.refresh(comp)
    return PlatformSettingsOut(
        participant_id_year=comp.participant_id_year,
        results_visible=comp.results_visible,
        admin_name=admin.full_name,
        admin_email=admin.email,
        admin_username=admin.username,
    )
