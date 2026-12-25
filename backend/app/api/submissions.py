"""Participant submission endpoints: multiple attempts, evidence and history."""
from __future__ import annotations

import uuid
from decimal import Decimal

from fastapi import APIRouter, HTTPException, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import joinedload

from app.core.dependencies import DbDep, ParticipantDep
from app.database.base import utcnow
from app.models import (
    Answer,
    Challenge,
    ChallengeStatus,
    CompetitionStatus,
    Evidence,
    Participant,
    Submission,
    SubmissionStatus,
)
from app.repositories.submissions import next_attempt_number
from app.schemas.submission import (
    ParticipantSubmissionListResponse,
    SubmissionParticipantOut,
    SubmitRequest,
)
from app.services import competition_service
from app.services.audit import log_audit
from app.services.submission_presenter import SUBMISSION_PARTICIPANT_OPTIONS, participant_submission_out

router = APIRouter(prefix="/participant", tags=["Participant · Submissions"])


def _not_accepting_detail(comp) -> str:
    if comp.status == CompetitionStatus.COMPLETED:
        return "The competition has ended. New submissions are not accepted."
    if comp.status == CompetitionStatus.PAUSED:
        return "The competition is paused. New submissions are not accepted while the timer is stopped."
    if comp.status in (CompetitionStatus.DRAFT, CompetitionStatus.READY):
        return "The competition has not started yet."
    return "The submission deadline has passed. New submissions are not accepted."


@router.post("/submissions", response_model=SubmissionParticipantOut, status_code=status.HTTP_201_CREATED)
def create_submission(
    payload: SubmitRequest, request: Request, participant: ParticipantDep, db: DbDep
) -> SubmissionParticipantOut:
    comp = competition_service.get_competition(db)
    comp = competition_service.sync_competition_state(db, comp)
    now = utcnow()
    if not competition_service.can_submit(comp, now):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=_not_accepting_detail(comp))

    challenge = db.execute(
        select(Challenge).options(joinedload(Challenge.questions)).where(Challenge.id == payload.challenge_id)
    ).scalars().first()
    if challenge is None or challenge.status != ChallengeStatus.PUBLISHED:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Challenge not found or not available.")

    questions = {question.id: question for question in challenge.questions}
    submitted_answers = {answer.question_id: answer for answer in payload.answers}
    unknown = set(submitted_answers.keys()) - set(questions.keys())
    if unknown:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="One or more answers refer to questions that do not belong to this challenge.",
        )
    missing = [
        question.prompt
        for question in sorted(challenge.questions, key=lambda item: item.order_index)
        if question.required and question.id not in submitted_answers
    ]
    if missing:
        preview = "; ".join(missing[:3])
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Answer all required questions. Missing: {preview}{'…' if len(missing) > 3 else ''}",
        )
    for evidence in payload.evidence:
        if evidence.question_id is not None and evidence.question_id not in questions:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="An evidence item refers to a question that does not belong to this challenge.",
            )

    # Serialise attempt numbers per participant.
    db.execute(select(Participant).where(Participant.id == participant.id).with_for_update()).scalar_one()
    attempt_number = next_attempt_number(db, participant.id, challenge.id)

    submission = Submission(
        participant_id=participant.id,
        challenge_id=challenge.id,
        attempt_number=attempt_number,
        latitude=Decimal(str(payload.latitude)) if payload.latitude is not None else None,
        longitude=Decimal(str(payload.longitude)) if payload.longitude is not None else None,
        methodology=payload.methodology,
        status=SubmissionStatus.SUBMITTED,
        submitted_at=utcnow(),
    )
    db.add(submission)
    db.flush()
    for answer in payload.answers:
        db.add(Answer(submission_id=submission.id, question_id=answer.question_id, answer_text=answer.answer_text))
    for item in payload.evidence:
        db.add(
            Evidence(
                submission_id=submission.id,
                source_url=item.source_url,
                source_description=item.source_description,
                question_id=item.question_id,
                notes=item.notes,
            )
        )
    log_audit(
        db, participant.user, "SUBMISSION_CREATED", "submission", submission.id,
        {
            "participant_code": participant.participant_code,
            "challenge_id": str(challenge.id),
            "attempt_number": attempt_number,
            "evidence_count": len(payload.evidence),
            "has_coordinates": payload.latitude is not None,
        },
        request,
    )
    db.commit()

    loaded = db.execute(
        select(Submission).options(*SUBMISSION_PARTICIPANT_OPTIONS).where(Submission.id == submission.id)
    ).scalars().one()
    return participant_submission_out(loaded, comp.results_visible)


@router.get("/submissions", response_model=ParticipantSubmissionListResponse)
def list_submissions(
    participant: ParticipantDep,
    db: DbDep,
    challenge_id: uuid.UUID | None = Query(default=None),
    status_filter: SubmissionStatus | None = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> ParticipantSubmissionListResponse:
    comp = competition_service.get_competition(db)
    comp = competition_service.sync_competition_state(db, comp)
    filters = [Submission.participant_id == participant.id]
    if challenge_id is not None:
        filters.append(Submission.challenge_id == challenge_id)
    if status_filter is not None:
        filters.append(Submission.status == status_filter)
    total = int(db.execute(select(func.count(Submission.id)).where(*filters)).scalar_one())
    submissions = db.execute(
        select(Submission)
        .options(*SUBMISSION_PARTICIPANT_OPTIONS)
        .where(*filters)
        .order_by(Submission.submitted_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).scalars().all()
    return ParticipantSubmissionListResponse(
        items=[participant_submission_out(item, comp.results_visible) for item in submissions],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/submissions/{submission_id}", response_model=SubmissionParticipantOut)
def get_submission(submission_id: uuid.UUID, participant: ParticipantDep, db: DbDep) -> SubmissionParticipantOut:
    comp = competition_service.get_competition(db)
    comp = competition_service.sync_competition_state(db, comp)
    submission = db.execute(
        select(Submission)
        .options(*SUBMISSION_PARTICIPANT_OPTIONS)
        .where(Submission.id == submission_id, Submission.participant_id == participant.id)
    ).scalars().first()
    if submission is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Submission not found.")
    return participant_submission_out(submission, comp.results_visible)
