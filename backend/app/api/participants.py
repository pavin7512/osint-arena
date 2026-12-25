"""Participant dashboard, challenge access and personal results."""
from __future__ import annotations

import logging
import uuid

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import joinedload

from app.core.dependencies import DbDep, ParticipantDep
from app.models import (
    CATEGORY_LABELS,
    Challenge,
    ChallengeScore,
    ChallengeStatus,
    CompetitionStatus,
    Submission,
    SubmissionStatus,
)
from app.schemas.challenge import (
    ParticipantChallengeDetail,
    ParticipantChallengeListResponse,
    ParticipantChallengeSummary,
    QuestionParticipantOut,
)
from app.schemas.submission import (
    ParticipantDashboardResponse,
    ParticipantDashboardStats,
    ParticipantResultsResponse,
    ResultChallengeOut,
)
from app.services import competition_service
from app.services.scoring_service import participant_challenge_scores, participant_score_summary
from app.services.storage_service import StorageError, storage_service
from app.services.submission_presenter import SUBMISSION_PARTICIPANT_OPTIONS, participant_submission_out

logger = logging.getLogger("photo_osint_arena.participants")
router = APIRouter(prefix="/participant", tags=["Participant"])

STARTED_STATES = (CompetitionStatus.LIVE, CompetitionStatus.PAUSED, CompetitionStatus.COMPLETED)


def _safe_image_url(challenge: Challenge) -> str | None:
    try:
        return storage_service.create_signed_image_url(challenge.id, challenge.image_path)
    except StorageError as exc:
        logger.error("Could not sign image URL for challenge %s: %s", challenge.id, exc)
        return None


def _required_image_url(challenge: Challenge) -> str:
    try:
        url = storage_service.create_signed_image_url(challenge.id, challenge.image_path)
    except StorageError as exc:
        logger.error("Could not sign image URL for challenge %s: %s", challenge.id, exc)
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="The challenge image is temporarily unavailable. Try again shortly.") from exc
    if not url:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Challenge image not found.")
    return url


def _published_challenges(db, started: bool) -> list[Challenge]:
    if not started:
        return []
    return db.execute(
        select(Challenge).where(Challenge.status == ChallengeStatus.PUBLISHED).order_by(Challenge.created_at.asc())
    ).scalars().all()


def _build_summaries(
    db,
    participant_id: uuid.UUID,
    challenges: list[Challenge],
    results_visible: bool,
    submissions: list[Submission] | None = None,
    scores: dict | None = None,
) -> list[ParticipantChallengeSummary]:
    if submissions is None:
        submissions = db.execute(
            select(Submission).where(Submission.participant_id == participant_id).order_by(Submission.attempt_number.asc())
        ).scalars().all()
    if scores is None:
        scores = participant_challenge_scores(db, participant_id)
    by_challenge: dict = {}
    for submission in submissions:
        by_challenge.setdefault(submission.challenge_id, []).append(submission)

    summaries: list[ParticipantChallengeSummary] = []
    for challenge in challenges:
        attempts = sorted(by_challenge.get(challenge.id, []), key=lambda item: item.attempt_number)
        score = scores.get(challenge.id)
        if not attempts:
            evaluation_status = "Not attempted"
        elif score is not None:
            evaluation_status = "Evaluated"
        elif any(item.status == SubmissionStatus.UNDER_REVIEW for item in attempts):
            evaluation_status = "Under Review"
        elif any(item.status == SubmissionStatus.SUBMITTED for item in attempts):
            evaluation_status = "Awaiting Review"
        elif all(item.status == SubmissionStatus.REJECTED for item in attempts):
            evaluation_status = "Rejected"
        else:
            evaluation_status = "In Review"
        summaries.append(
            ParticipantChallengeSummary(
                id=challenge.id,
                title=challenge.title,
                description=challenge.description,
                difficulty=challenge.difficulty,
                category=challenge.category,
                category_label=CATEGORY_LABELS.get(challenge.category.value, challenge.category.value),
                max_marks=challenge.max_marks,
                image_url=_safe_image_url(challenge),
                attempt_count=len(attempts),
                latest_status=attempts[-1].status.value if attempts else None,
                best_score=float(score.score) if (results_visible and score is not None) else None,
                score_released=bool(results_visible and score is not None),
                evaluation_status=evaluation_status,
            )
        )
    return summaries


@router.get("/dashboard", response_model=ParticipantDashboardResponse)
def dashboard(participant: ParticipantDep, db: DbDep) -> ParticipantDashboardResponse:
    comp = competition_service.get_competition(db)
    comp = competition_service.sync_competition_state(db, comp)
    started = comp.status in STARTED_STATES
    published = _published_challenges(db, started)
    own_submissions = db.execute(
        select(Submission)
        .options(*SUBMISSION_PARTICIPANT_OPTIONS)
        .where(Submission.participant_id == participant.id)
        .order_by(Submission.submitted_at.desc())
    ).scalars().all()
    summaries = _build_summaries(db, participant.id, published, comp.results_visible, submissions=own_submissions)

    attempts_submitted = len(own_submissions)
    challenges_attempted = len({item.challenge_id for item in own_submissions})
    pending = sum(1 for item in own_submissions if item.status in (SubmissionStatus.SUBMITTED, SubmissionStatus.UNDER_REVIEW))
    recent = [participant_submission_out(item, comp.results_visible) for item in own_submissions[:5]]

    total_score = None
    max_available = 0.0
    percentage = None
    if comp.results_visible:
        score_summary = participant_score_summary(db, participant)
        total_score = float(score_summary["total_score"])
        max_available = float(score_summary["max_available"])
        percentage = float(score_summary["percentage"])

    user = participant.user
    return ParticipantDashboardResponse(
        participant_code=participant.participant_code,
        full_name=user.full_name if user else "",
        college=participant.college,
        competition=competition_service.to_competition_out(db, comp),
        results_visible=comp.results_visible,
        total_score=total_score,
        max_available=max_available,
        percentage=percentage,
        stats=ParticipantDashboardStats(
            available_challenges=len(published),
            attempts_submitted=attempts_submitted,
            challenges_attempted=challenges_attempted,
            pending_evaluations=pending,
        ),
        challenges=[summary.model_dump(mode="json") for summary in summaries],
        recent_submissions=recent,
    )


@router.get("/challenges", response_model=ParticipantChallengeListResponse)
def list_challenges(participant: ParticipantDep, db: DbDep) -> ParticipantChallengeListResponse:
    comp = competition_service.get_competition(db)
    comp = competition_service.sync_competition_state(db, comp)
    started = comp.status in STARTED_STATES
    published = _published_challenges(db, started)
    summaries = _build_summaries(db, participant.id, published, comp.results_visible)
    return ParticipantChallengeListResponse(
        items=summaries,
        total=len(summaries),
        competition_status=comp.status.value,
        is_open=competition_service.can_submit(comp),
    )


@router.get("/challenges/{challenge_id}", response_model=ParticipantChallengeDetail)
def challenge_detail(challenge_id: uuid.UUID, participant: ParticipantDep, db: DbDep) -> ParticipantChallengeDetail:
    comp = competition_service.get_competition(db)
    comp = competition_service.sync_competition_state(db, comp)
    if comp.status not in STARTED_STATES:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Challenges are not available until the competition starts.")
    challenge = db.get(Challenge, challenge_id)
    if challenge is None or challenge.status != ChallengeStatus.PUBLISHED:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Challenge not found.")
    attempt_total = int(
        db.execute(
            select(func.count(Submission.id)).where(
                Submission.participant_id == participant.id, Submission.challenge_id == challenge.id
            )
        ).scalar_one()
    )
    now = competition_service.utcnow()
    return ParticipantChallengeDetail(
        id=challenge.id,
        title=challenge.title,
        description=challenge.description,
        difficulty=challenge.difficulty,
        category=challenge.category,
        category_label=CATEGORY_LABELS.get(challenge.category.value, challenge.category.value),
        max_marks=challenge.max_marks,
        hints=list(challenge.hints or []),
        image_url=_required_image_url(challenge),
        image_filename=challenge.image_filename,
        questions=[
            QuestionParticipantOut(
                id=q.id, prompt=q.prompt, question_type=q.question_type, required=q.required, order_index=q.order_index
            )
            for q in sorted(challenge.questions, key=lambda item: item.order_index)
        ],
        attempt_count=attempt_total,
        competition_status=comp.status.value,
        can_submit=competition_service.can_submit(comp, now),
        server_time=now,
        remaining_seconds=competition_service.remaining_seconds(comp, now),
        published_at=challenge.published_at,
    )


@router.get("/results", response_model=ParticipantResultsResponse)
def results(participant: ParticipantDep, db: DbDep) -> ParticipantResultsResponse:
    comp = competition_service.get_competition(db)
    comp = competition_service.sync_competition_state(db, comp)
    if not comp.results_visible:
        return ParticipantResultsResponse(
            visible=False,
            message="Results have not been released by the organizer.",
            participant_code=participant.participant_code,
        )
    published = db.execute(
        select(Challenge).where(Challenge.status == ChallengeStatus.PUBLISHED).order_by(Challenge.created_at.asc())
    ).scalars().all()
    scores = participant_challenge_scores(db, participant.id)
    summary = participant_score_summary(db, participant)
    selected_ids = [score.submission_id for score in scores.values()]
    selected_submissions: dict = {}
    if selected_ids:
        selected_submissions = {
            sub.id: sub
            for sub in db.execute(select(Submission).where(Submission.id.in_(selected_ids))).scalars().all()
        }
    challenge_rows: list[ResultChallengeOut] = []
    for challenge in published:
        score = scores.get(challenge.id)
        if score is None:
            challenge_rows.append(ResultChallengeOut(challenge_id=challenge.id, title=challenge.title, max_marks=challenge.max_marks))
            continue
        selected = selected_submissions.get(score.submission_id)
        challenge_rows.append(
            ResultChallengeOut(
                challenge_id=challenge.id,
                title=challenge.title,
                max_marks=challenge.max_marks,
                best_score=float(score.score),
                percentage=float(score.percentage),
                selected_attempt=selected.attempt_number if selected else None,
                submission_id=score.submission_id,
                evidence_score=float(score.evidence_score),
                geo_accuracy_score=float(score.geo_accuracy_score),
                submitted_at=selected.submitted_at if selected else None,
                finalized_at=selected.finalized_at if selected else None,
            )
        )
    return ParticipantResultsResponse(
        visible=True,
        participant_code=participant.participant_code,
        total_score=float(summary["total_score"]),
        max_available=float(summary["max_available"]),
        percentage=float(summary["percentage"]),
        challenges=challenge_rows,
    )
