"""Judge evaluation endpoints and administrator finalisation workflow."""
from __future__ import annotations

import logging
import uuid
from decimal import Decimal, ROUND_HALF_UP

from fastapi import APIRouter, HTTPException, Query, Request, status
from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import joinedload, selectinload

from app.core.dependencies import AdminDep, DbDep, JudgeDep
from app.database.base import utcnow
from app.models import (
    Answer,
    CATEGORY_LABELS,
    Challenge,
    Evaluation,
    EvaluationStatus,
    Judge,
    Participant,
    Submission,
    SubmissionStatus,
    User,
)
from app.schemas.common import MessageResponse
from app.schemas.evaluation import (
    EvaluationCreate,
    EvaluationOut,
    EvaluationUpdate,
    FinalizeEvaluationRequest,
    JudgeAssignedChallenge,
    JudgeDashboardResponse,
    JudgeEvaluationHistoryItem,
    JudgeEvaluationListResponse,
    JudgeSubmissionDetail,
    JudgeSubmissionListResponse,
    JudgeSubmissionSummary,
    RejectSubmissionRequest,
)
from app.schemas.submission import AnswerReviewOut, EvidenceOut
from app.services.audit import log_audit
from app.services.scoring_service import recalc_participant_challenge
from app.services.storage_service import StorageError, storage_service

logger = logging.getLogger("photo_osint_arena.evaluations")

judge_router = APIRouter(prefix="/judge", tags=["Judge"])
admin_eval_router = APIRouter(prefix="/admin", tags=["Admin · Evaluations"])

TWO_PLACES = Decimal("0.01")
PENDING_STATUSES = (SubmissionStatus.SUBMITTED, SubmissionStatus.UNDER_REVIEW)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _round(value: Decimal) -> Decimal:
    return value.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def _validate_criteria(rubric: list[dict], submitted: dict[str, float]) -> tuple[dict[str, float], Decimal]:
    criteria = rubric or []
    if not criteria:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This challenge has no evaluation rubric configured.")
    allowed = {str(item["key"]): item for item in criteria}
    unknown = set(submitted.keys()) - set(allowed.keys())
    if unknown:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Unknown rubric criteria: {', '.join(sorted(unknown))}.",
        )
    cleaned: dict[str, float] = {}
    total = Decimal("0")
    for key, criterion in allowed.items():
        label = criterion.get("label", key)
        try:
            mark = Decimal(str(submitted.get(key, 0)))
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"'{label}' must be a number.") from exc
        if not mark.is_finite():
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"'{label}' must be a finite number.")
        mark = _round(mark)
        maximum = _round(Decimal(str(criterion.get("max_marks", 0))))
        if mark < 0 or mark > maximum:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"'{label}' must be between 0 and {maximum.normalize()} marks.",
            )
        cleaned[key] = float(mark)
        total += mark
    return cleaned, _round(total)


def _resolve_suspicion(flag: bool, reason: str | None) -> tuple[bool, str | None]:
    if flag:
        reason = (reason or "").strip()
        if not reason:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Provide a reason when flagging a submission as suspicious.",
            )
        return True, reason
    return False, None


def _evaluation_out(ev: Evaluation, submission: Submission) -> EvaluationOut:
    if ev.judge is None:
        db_judge = None
    else:
        db_judge = ev.judge
    judge_name = db_judge.user.full_name if db_judge and db_judge.user else "Judge"
    return EvaluationOut(
        id=ev.id,
        submission_id=ev.submission_id,
        judge_id=ev.judge_id,
        judge_name=judge_name,
        criteria_scores={str(k): float(v) for k, v in (ev.criteria_scores or {}).items()},
        total_score=float(ev.total_score),
        comments=ev.comments,
        status=ev.status,
        is_suspicious=ev.is_suspicious,
        suspicious_reason=ev.suspicious_reason,
        is_final=submission.final_evaluation_id == ev.id,
        created_at=ev.created_at,
        updated_at=ev.updated_at,
    )


def _submission_options(*, include_questions: bool = False, include_answers: bool = False):
    challenge_option = joinedload(Submission.challenge)
    if include_questions:
        challenge_option = challenge_option.selectinload(Challenge.questions)
    options = [
        joinedload(Submission.participant).joinedload(Participant.user),
        challenge_option,
        selectinload(Submission.evaluations).joinedload(Evaluation.judge).joinedload(Judge.user),
        joinedload(Submission.final_evaluation),
    ]
    if include_answers:
        options.extend(
            [
                selectinload(Submission.answers).joinedload(Answer.question),
                selectinload(Submission.evidence),
            ]
        )
    return tuple(options)


def _judge_summary(submission: Submission, judge_id: uuid.UUID) -> JudgeSubmissionSummary:
    mine = next((ev for ev in submission.evaluations if ev.judge_id == judge_id), None)
    participant = submission.participant
    return JudgeSubmissionSummary(
        id=submission.id,
        participant_code=participant.participant_code,
        participant_name=participant.user.full_name if participant.user else "",
        college=participant.college,
        challenge_id=submission.challenge_id,
        challenge_title=submission.challenge.title if submission.challenge else "",
        attempt_number=submission.attempt_number,
        status=submission.status,
        submitted_at=submission.submitted_at,
        my_evaluation_id=mine.id if mine else None,
        my_evaluation_status=mine.status if mine else None,
        my_total_score=float(mine.total_score) if mine else None,
        is_final=bool(mine and submission.final_evaluation_id == mine.id),
        finalized_at=submission.finalized_at,
    )


def _safe_image_url(challenge: Challenge) -> str | None:
    try:
        return storage_service.create_signed_image_url(challenge.id, challenge.image_path)
    except StorageError as exc:
        logger.error("Could not sign image URL for challenge %s: %s", challenge.id, exc)
        return None


# ---------------------------------------------------------------------------
# Judge dashboard, queue and detail
# ---------------------------------------------------------------------------
@judge_router.get("/dashboard", response_model=JudgeDashboardResponse)
def judge_dashboard(judge: JudgeDep, db: DbDep) -> JudgeDashboardResponse:
    pending_count = int(
        db.execute(select(func.count(Submission.id)).where(Submission.status.in_(PENDING_STATUSES))).scalar_one()
    )
    total_submissions = int(db.execute(select(func.count(Submission.id))).scalar_one())
    my_completed = int(
        db.execute(
            select(func.count(Evaluation.id)).where(
                Evaluation.judge_id == judge.id, Evaluation.status == EvaluationStatus.COMPLETED
            )
        ).scalar_one()
    )
    my_draft = int(
        db.execute(
            select(func.count(Evaluation.id)).where(
                Evaluation.judge_id == judge.id, Evaluation.status == EvaluationStatus.DRAFT
            )
        ).scalar_one()
    )

    rows = db.execute(
        select(
            Challenge.id,
            Challenge.title,
            func.count(Submission.id),
            func.coalesce(func.sum(case((Submission.status.in_(PENDING_STATUSES), 1), else_=0)), 0),
            func.coalesce(func.sum(case((Submission.status == SubmissionStatus.EVALUATED, 1), else_=0)), 0),
        )
        .join(Submission, Submission.challenge_id == Challenge.id)
        .group_by(Challenge.id, Challenge.title)
        .order_by(Challenge.title.asc())
    ).all()
    assigned = [
        JudgeAssignedChallenge(
            challenge_id=row[0],
            title=row[1],
            submission_count=int(row[2]),
            pending_count=int(row[3]),
            finalized_count=int(row[4]),
        )
        for row in rows
    ]

    queue = db.execute(
        select(Submission)
        .options(*_submission_options())
        .where(Submission.status.in_(PENDING_STATUSES))
        .order_by(Submission.submitted_at.desc())
        .limit(8)
    ).scalars().all()

    return JudgeDashboardResponse(
        pending_submissions=pending_count,
        completed_evaluations=my_completed,
        draft_evaluations=my_draft,
        total_submissions=total_submissions,
        submissions_evaluated_by_me=my_completed,
        assigned_challenges=assigned,
        pending_queue=[_judge_summary(item, judge.id) for item in queue],
    )


@judge_router.get("/submissions", response_model=JudgeSubmissionListResponse)
def judge_submissions(
    judge: JudgeDep,
    db: DbDep,
    search: str | None = Query(default=None, max_length=120),
    challenge_id: uuid.UUID | None = Query(default=None),
    status_filter: SubmissionStatus | None = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
) -> JudgeSubmissionListResponse:
    query = (
        select(Submission)
        .options(*_submission_options())
        .join(Participant, Submission.participant_id == Participant.id)
        .join(User, Participant.user_id == User.id)
        .join(Challenge, Submission.challenge_id == Challenge.id)
    )
    count_query = (
        select(func.count(Submission.id))
        .join(Participant, Submission.participant_id == Participant.id)
        .join(User, Participant.user_id == User.id)
        .join(Challenge, Submission.challenge_id == Challenge.id)
    )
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
    if challenge_id is not None:
        filters.append(Submission.challenge_id == challenge_id)
    if status_filter is not None:
        filters.append(Submission.status == status_filter)
    if filters:
        query = query.where(*filters)
        count_query = count_query.where(*filters)
    total = int(db.execute(count_query).scalar_one())
    submissions = db.execute(
        query.order_by(Submission.submitted_at.desc()).offset((page - 1) * page_size).limit(page_size)
    ).scalars().all()
    return JudgeSubmissionListResponse(
        items=[_judge_summary(item, judge.id) for item in submissions],
        total=total,
        page=page,
        page_size=page_size,
    )


@judge_router.get("/submissions/{submission_id}", response_model=JudgeSubmissionDetail)
def judge_submission_detail(submission_id: uuid.UUID, judge: JudgeDep, db: DbDep) -> JudgeSubmissionDetail:
    submission = db.execute(
        select(Submission)
        .options(*_submission_options(include_questions=True, include_answers=True))
        .where(Submission.id == submission_id)
    ).scalars().first()
    if submission is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Submission not found.")
    challenge = submission.challenge
    participant = submission.participant
    answers_by_question = {answer.question_id: answer for answer in submission.answers}
    answers_out: list[AnswerReviewOut] = []
    for question in sorted(challenge.questions, key=lambda q: q.order_index):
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
    mine = next((ev for ev in submission.evaluations if ev.judge_id == judge.id), None)
    return JudgeSubmissionDetail(
        id=submission.id,
        participant_code=participant.participant_code,
        participant_name=participant.user.full_name if participant.user else "",
        college=participant.college,
        challenge_id=challenge.id,
        challenge_title=challenge.title,
        challenge_description=challenge.description,
        challenge_category=challenge.category.value,
        challenge_difficulty=challenge.difficulty.value,
        category_label=CATEGORY_LABELS.get(challenge.category.value, challenge.category.value),
        attempt_number=submission.attempt_number,
        status=submission.status,
        submitted_at=submission.submitted_at,
        latitude=float(submission.latitude) if submission.latitude is not None else None,
        longitude=float(submission.longitude) if submission.longitude is not None else None,
        methodology=submission.methodology,
        answers=answers_out,
        evidence=[
            EvidenceOut(
                id=item.id, source_url=item.source_url, source_description=item.source_description,
                question_id=item.question_id, notes=item.notes,
            )
            for item in submission.evidence
        ],
        image_url=_safe_image_url(challenge),
        hints=list(challenge.hints or []),
        official_answer_key=challenge.official_answer_key,
        evaluation_criteria=list(challenge.evaluation_criteria or []),
        max_marks=challenge.max_marks,
        my_evaluation=_evaluation_out(mine, submission) if mine else None,
        finalized=submission.final_evaluation_id is not None,
        finalized_at=submission.finalized_at,
        can_evaluate=submission.status != SubmissionStatus.REJECTED,
        rejected_reason=submission.rejected_reason,
    )


# ---------------------------------------------------------------------------
# Judge evaluations
# ---------------------------------------------------------------------------
@judge_router.get("/evaluations", response_model=JudgeEvaluationListResponse)
def judge_evaluation_history(
    judge: JudgeDep,
    db: DbDep,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
) -> JudgeEvaluationListResponse:
    total = int(
        db.execute(select(func.count(Evaluation.id)).where(Evaluation.judge_id == judge.id)).scalar_one()
    )
    evaluations = db.execute(
        select(Evaluation)
        .options(
            joinedload(Evaluation.submission).joinedload(Submission.participant).joinedload(Participant.user),
            joinedload(Evaluation.submission).joinedload(Submission.challenge),
        )
        .where(Evaluation.judge_id == judge.id)
        .order_by(Evaluation.updated_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).scalars().all()
    items: list[JudgeEvaluationHistoryItem] = []
    for ev in evaluations:
        submission = ev.submission
        participant = submission.participant
        items.append(
            JudgeEvaluationHistoryItem(
                id=ev.id,
                submission_id=ev.submission_id,
                participant_code=participant.participant_code,
                participant_name=participant.user.full_name if participant.user else "",
                challenge_title=submission.challenge.title if submission.challenge else "",
                attempt_number=submission.attempt_number,
                total_score=float(ev.total_score),
                status=ev.status,
                is_suspicious=ev.is_suspicious,
                is_final=submission.final_evaluation_id == ev.id,
                created_at=ev.created_at,
                updated_at=ev.updated_at,
            )
        )
    return JudgeEvaluationListResponse(items=items, total=total, page=page, page_size=page_size)


@judge_router.post("/evaluations", response_model=EvaluationOut, status_code=status.HTTP_201_CREATED)
def create_evaluation(payload: EvaluationCreate, request: Request, judge: JudgeDep, db: DbDep) -> EvaluationOut:
    submission = db.execute(
        select(Submission)
        .options(joinedload(Submission.challenge), selectinload(Submission.evaluations))
        .where(Submission.id == payload.submission_id)
    ).scalars().first()
    if submission is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Submission not found.")
    if submission.status == SubmissionStatus.REJECTED:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Rejected submissions cannot be evaluated.")
    existing = next((ev for ev in submission.evaluations if ev.judge_id == judge.id), None)
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You already have an evaluation for this submission. Revise that evaluation instead.",
        )
    challenge = submission.challenge
    cleaned, total = _validate_criteria(list(challenge.evaluation_criteria or []), payload.criteria_scores)
    if total > Decimal(challenge.max_marks):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Total marks ({total}) cannot exceed the challenge maximum ({challenge.max_marks}).",
        )
    suspicious, reason = _resolve_suspicion(payload.is_suspicious, payload.suspicious_reason)
    complete = bool(payload.complete)
    evaluation = Evaluation(
        submission_id=submission.id,
        judge_id=judge.id,
        criteria_scores=cleaned,
        total_score=total,
        comments=payload.comments or "",
        status=EvaluationStatus.COMPLETED if complete else EvaluationStatus.DRAFT,
        is_suspicious=suspicious,
        suspicious_reason=reason,
    )
    db.add(evaluation)
    if submission.status == SubmissionStatus.SUBMITTED:
        submission.status = SubmissionStatus.UNDER_REVIEW
        submission.updated_at = utcnow()
    try:
        db.flush()
    except Exception:
        db.rollback()
        raise
    log_audit(
        db, judge.user, "EVALUATION_COMPLETED" if complete else "EVALUATION_DRAFT_CREATED", "evaluation", evaluation.id,
        {
            "submission_id": str(submission.id),
            "attempt_number": submission.attempt_number,
            "total_score": float(total),
            "max_marks": challenge.max_marks,
            "is_suspicious": suspicious,
        },
        request,
    )
    db.commit()
    db.refresh(evaluation)
    evaluation.judge = judge
    return _evaluation_out(evaluation, submission)


@judge_router.patch("/evaluations/{evaluation_id}", response_model=EvaluationOut)
def update_evaluation(
    evaluation_id: uuid.UUID, payload: EvaluationUpdate, request: Request, judge: JudgeDep, db: DbDep
) -> EvaluationOut:
    evaluation = db.execute(
        select(Evaluation)
        .options(joinedload(Evaluation.judge).joinedload(Judge.user))
        .where(Evaluation.id == evaluation_id)
    ).scalars().first()
    if evaluation is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Evaluation not found.")
    if evaluation.judge_id != judge.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You can only revise your own evaluations.")
    submission = db.execute(
        select(Submission).options(joinedload(Submission.challenge)).where(Submission.id == evaluation.submission_id)
    ).scalars().first()
    if submission is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Submission not found.")
    if submission.status == SubmissionStatus.REJECTED:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Rejected submissions cannot be evaluated.")

    old_total = float(evaluation.total_score)
    old_status = evaluation.status
    old_scores = dict(evaluation.criteria_scores or {})

    if payload.criteria_scores is not None:
        cleaned, total = _validate_criteria(list(submission.challenge.evaluation_criteria or []), payload.criteria_scores)
        if total > Decimal(submission.challenge.max_marks):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Total marks ({total}) cannot exceed the challenge maximum ({submission.challenge.max_marks}).",
            )
        evaluation.criteria_scores = cleaned
        evaluation.total_score = total

    if "comments" in payload.model_fields_set:
        evaluation.comments = payload.comments or ""

    new_flag = payload.is_suspicious if payload.is_suspicious is not None else evaluation.is_suspicious
    if "suspicious_reason" in payload.model_fields_set:
        reason_input = payload.suspicious_reason
    else:
        reason_input = evaluation.suspicious_reason
    suspicious, reason = _resolve_suspicion(bool(new_flag), reason_input)
    evaluation.is_suspicious = suspicious
    evaluation.suspicious_reason = reason

    new_complete = (payload.complete if payload.complete is not None else old_status == EvaluationStatus.COMPLETED)
    is_final = submission.final_evaluation_id == evaluation.id
    if is_final and not new_complete:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This evaluation is finalized. Ask an administrator to unfinalize the submission before returning it to draft.",
        )
    evaluation.status = EvaluationStatus.COMPLETED if new_complete else EvaluationStatus.DRAFT
    evaluation.updated_at = utcnow()
    db.flush()

    if evaluation.status == EvaluationStatus.COMPLETED and old_status != EvaluationStatus.COMPLETED:
        action = "EVALUATION_COMPLETED"
    elif evaluation.status != EvaluationStatus.COMPLETED and old_status == EvaluationStatus.COMPLETED:
        action = "EVALUATION_RETURNED_TO_DRAFT"
    else:
        action = "EVALUATION_REVISED"
    log_audit(
        db, judge.user, action, "evaluation", evaluation.id,
        {
            "submission_id": str(submission.id),
            "old_total": old_total,
            "new_total": float(evaluation.total_score),
            "old_status": old_status.value,
            "new_status": evaluation.status.value,
            "old_criteria_scores": old_scores,
            "new_criteria_scores": evaluation.criteria_scores,
            "is_suspicious": evaluation.is_suspicious,
            "was_final": is_final,
        },
        request,
    )

    # If this evaluation is the finalized one, changing it recalculates scores immediately.
    if is_final and evaluation.status == EvaluationStatus.COMPLETED:
        recalc_participant_challenge(
            db,
            submission.participant_id,
            submission.challenge_id,
            actor=judge.user,
            request=request,
            reason="EVALUATION_REVISED",
        )
    db.commit()
    db.refresh(evaluation)
    # Refresh the relationship without overwriting the ownership check above.
    evaluation = db.execute(
        select(Evaluation)
        .options(joinedload(Evaluation.judge).joinedload(Judge.user))
        .where(Evaluation.id == evaluation_id)
    ).scalars().one()
    submission = db.get(Submission, evaluation.submission_id)
    return _evaluation_out(evaluation, submission)


# ---------------------------------------------------------------------------
# Administrator evaluation management and explicit finalisation
# ---------------------------------------------------------------------------
def _load_submission_for_admin(db, submission_id: uuid.UUID) -> Submission:
    submission = db.execute(
        select(Submission)
        .options(selectinload(Submission.evaluations))
        .where(Submission.id == submission_id)
    ).scalars().first()
    if submission is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Submission not found.")
    return submission


@admin_eval_router.post("/submissions/{submission_id}/finalize", response_model=MessageResponse)
def finalize_submission(
    submission_id: uuid.UUID, payload: FinalizeEvaluationRequest, request: Request, admin: AdminDep, db: DbDep
) -> MessageResponse:
    submission = _load_submission_for_admin(db, submission_id)
    if submission.status == SubmissionStatus.REJECTED:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Reopen the rejected submission before finalizing an evaluation.")
    evaluation = next((ev for ev in submission.evaluations if ev.id == payload.evaluation_id), None)
    if evaluation is None:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="This evaluation does not belong to the submission.")
    if evaluation.status != EvaluationStatus.COMPLETED:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Only a completed evaluation can be finalized.")
    if submission.final_evaluation_id == evaluation.id and submission.status == SubmissionStatus.EVALUATED:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This evaluation is already finalized.")
    if Decimal(evaluation.total_score) > Decimal(submission.challenge.max_marks):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="The evaluation total exceeds the challenge maximum marks.")

    now = utcnow()
    submission.final_evaluation_id = evaluation.id
    submission.status = SubmissionStatus.EVALUATED
    submission.finalized_by = admin.id
    submission.finalized_at = now
    submission.rejected_reason = None
    submission.updated_at = now
    db.flush()
    log_audit(
        db, admin, "EVALUATION_FINALIZED", "submission", submission.id,
        {
            "evaluation_id": str(evaluation.id),
            "judge_id": str(evaluation.judge_id),
            "total_score": float(evaluation.total_score),
            "max_marks": submission.challenge.max_marks,
            "attempt_number": submission.attempt_number,
            "is_suspicious": evaluation.is_suspicious,
        },
        request,
    )
    recalc_participant_challenge(
        db, submission.participant_id, submission.challenge_id, actor=admin, request=request, reason="EVALUATION_FINALIZED"
    )
    db.commit()
    return MessageResponse(message=f"Evaluation finalized with {float(evaluation.total_score):.2f}/{submission.challenge.max_marks} marks. Scores recalculated.")


@admin_eval_router.post("/submissions/{submission_id}/unfinalize", response_model=MessageResponse)
def unfinalize_submission(submission_id: uuid.UUID, request: Request, admin: AdminDep, db: DbDep) -> MessageResponse:
    submission = _load_submission_for_admin(db, submission_id)
    if submission.status != SubmissionStatus.EVALUATED or submission.final_evaluation_id is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This submission is not finalized, so it cannot be unfinalized.")
    previous_evaluation_id = str(submission.final_evaluation_id)
    submission.final_evaluation_id = None
    submission.finalized_at = None
    submission.finalized_by = None
    submission.status = SubmissionStatus.UNDER_REVIEW
    submission.updated_at = utcnow()
    db.flush()
    log_audit(
        db, admin, "EVALUATION_UNFINALIZED", "submission", submission.id,
        {"previous_evaluation_id": previous_evaluation_id}, request,
    )
    recalc_participant_challenge(
        db, submission.participant_id, submission.challenge_id, actor=admin, request=request, reason="FINALIZATION_REVERSED"
    )
    db.commit()
    return MessageResponse(message="Finalization removed. The submission is under review again and its counting score was recalculated.")


@admin_eval_router.post("/submissions/{submission_id}/reject", response_model=MessageResponse)
def reject_submission(
    submission_id: uuid.UUID, payload: RejectSubmissionRequest, request: Request, admin: AdminDep, db: DbDep
) -> MessageResponse:
    submission = _load_submission_for_admin(db, submission_id)
    if submission.status == SubmissionStatus.REJECTED:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This submission is already rejected.")
    previous_final = str(submission.final_evaluation_id) if submission.final_evaluation_id else None
    submission.status = SubmissionStatus.REJECTED
    submission.rejected_reason = payload.reason
    submission.final_evaluation_id = None
    submission.finalized_at = None
    submission.finalized_by = None
    submission.updated_at = utcnow()
    db.flush()
    log_audit(
        db, admin, "SUBMISSION_REJECTED", "submission", submission.id,
        {"reason": payload.reason, "previous_final_evaluation_id": previous_final}, request,
    )
    recalc_participant_challenge(
        db, submission.participant_id, submission.challenge_id, actor=admin, request=request, reason="SUBMISSION_REJECTED"
    )
    db.commit()
    return MessageResponse(message="Submission rejected. It is excluded from all scores. Evaluations are retained for audit.")


@admin_eval_router.post("/submissions/{submission_id}/reopen", response_model=MessageResponse)
def reopen_submission(submission_id: uuid.UUID, request: Request, admin: AdminDep, db: DbDep) -> MessageResponse:
    submission = _load_submission_for_admin(db, submission_id)
    if submission.status != SubmissionStatus.REJECTED:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Only a rejected submission can be reopened.")
    submission.status = SubmissionStatus.UNDER_REVIEW if submission.evaluations else SubmissionStatus.SUBMITTED
    submission.rejected_reason = None
    submission.updated_at = utcnow()
    log_audit(db, admin, "SUBMISSION_REOPENED", "submission", submission.id, {}, request)
    db.commit()
    return MessageResponse(message="Submission reopened for review. It is not counted until an evaluation is finalized.")
