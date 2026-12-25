"""Automatic scoring engine, highest-attempt selection and private leaderboard."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP

from fastapi import Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database.base import as_utc, utcnow
from app.models import (
    Challenge,
    ChallengeScore,
    ChallengeStatus,
    Evaluation,
    EvaluationStatus,
    Participant,
    Submission,
    SubmissionStatus,
    User,
)
from app.services.audit import log_audit

TWO_PLACES = Decimal("0.01")
MIN_TIME = datetime.min.replace(tzinfo=timezone.utc)
MAX_TIME = datetime.max.replace(tzinfo=timezone.utc)


def _decimal(value) -> Decimal:
    if value is None:
        return Decimal("0")
    return Decimal(str(value))


def _round(value: Decimal) -> Decimal:
    return value.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def _criteria_value(evaluation: Evaluation, key: str) -> Decimal:
    scores = evaluation.criteria_scores or {}
    try:
        return _decimal(scores.get(key, 0))
    except Exception:
        return Decimal("0")


def _evaluation_is_valid(submission: Submission, evaluation: Evaluation | None) -> bool:
    return bool(
        evaluation is not None
        and submission.status == SubmissionStatus.EVALUATED
        and submission.final_evaluation_id == evaluation.id
        and evaluation.submission_id == submission.id
        and evaluation.status == EvaluationStatus.COMPLETED
    )


def _selected_candidate(db: Session, participant_id, challenge: Challenge) -> tuple[Submission, Evaluation] | None:
    """Return the highest valid evaluated attempt. Earlier submission wins a score tie."""
    submissions = db.execute(
        select(Submission).where(
            Submission.participant_id == participant_id,
            Submission.challenge_id == challenge.id,
            Submission.status == SubmissionStatus.EVALUATED,
            Submission.final_evaluation_id.is_not(None),
        )
    ).scalars().all()
    candidates: list[tuple[Submission, Evaluation]] = []
    for submission in submissions:
        evaluation = submission.final_evaluation or db.get(Evaluation, submission.final_evaluation_id)
        if _evaluation_is_valid(submission, evaluation):
            candidates.append((submission, evaluation))
    if not candidates:
        return None
    # Negative score for descending order, then earlier submitted_at.
    return min(candidates, key=lambda pair: (-_decimal(pair[1].total_score), as_utc(pair[0].submitted_at) or MAX_TIME))


def recalc_participant_challenge(
    db: Session,
    participant_id,
    challenge_id,
    *,
    actor: User | None = None,
    request: Request | None = None,
    reason: str = "EVALUATION_CHANGED",
) -> ChallengeScore | None:
    """Recalculate one participant's counting score for one challenge. Caller commits."""
    challenge = db.get(Challenge, challenge_id)
    existing = db.execute(
        select(ChallengeScore).where(
            ChallengeScore.participant_id == participant_id,
            ChallengeScore.challenge_id == challenge_id,
        )
    ).scalar_one_or_none()

    selected = None
    if challenge is not None and challenge.status == ChallengeStatus.PUBLISHED:
        selected = _selected_candidate(db, participant_id, challenge)

    if selected is None:
        if existing is not None:
            old_score = float(existing.score)
            db.delete(existing)
            db.flush()
            log_audit(
                db, actor, "SCORE_REMOVED", "challenge_score",
                f"{participant_id}:{challenge_id}",
                {"reason": reason, "old_score": old_score, "challenge_id": str(challenge_id), "participant_id": str(participant_id)},
                request,
            )
        return None

    submission, evaluation = selected
    max_marks = int(challenge.max_marks)
    score = _round(_decimal(evaluation.total_score))
    evidence = _round(_criteria_value(evaluation, "evidence_verification"))
    geo = _round(_criteria_value(evaluation, "geographical_accuracy"))
    percentage = _round((score / Decimal(max_marks)) * Decimal("100")) if max_marks > 0 else Decimal("0.00")

    old_snapshot = None
    if existing is not None:
        old_snapshot = (str(existing.submission_id), str(existing.evaluation_id), str(existing.score))
        existing.submission_id = submission.id
        existing.evaluation_id = evaluation.id
        existing.score = score
        existing.max_marks = max_marks
        existing.evidence_score = evidence
        existing.geo_accuracy_score = geo
        existing.percentage = percentage
        score_row = existing
    else:
        score_row = ChallengeScore(
            participant_id=participant_id,
            challenge_id=challenge_id,
            submission_id=submission.id,
            evaluation_id=evaluation.id,
            score=score,
            max_marks=max_marks,
            evidence_score=evidence,
            geo_accuracy_score=geo,
            percentage=percentage,
        )
        db.add(score_row)
        db.flush()

    new_snapshot = (str(submission.id), str(evaluation.id), str(score))
    if old_snapshot != new_snapshot:
        log_audit(
            db, actor, "SCORE_CALCULATED" if old_snapshot is None else "SCORE_UPDATED", "challenge_score",
            f"{participant_id}:{challenge_id}",
            {
                "reason": reason,
                "old": old_snapshot,
                "new": new_snapshot,
                "max_marks": max_marks,
                "percentage": str(percentage),
                "attempt_number": submission.attempt_number,
                "participant_id": str(participant_id),
                "challenge_id": str(challenge_id),
            },
            request,
        )
    return score_row


def recalc_challenge_for_all(db: Session, challenge_id, *, actor: User | None = None, request: Request | None = None, reason: str) -> None:
    participant_ids = set(
        db.execute(select(ChallengeScore.participant_id).where(ChallengeScore.challenge_id == challenge_id)).scalars().all()
    )
    participant_ids.update(
        db.execute(select(Submission.participant_id).where(Submission.challenge_id == challenge_id).distinct()).scalars().all()
    )
    for participant_id in participant_ids:
        recalc_participant_challenge(db, participant_id, challenge_id, actor=actor, request=request, reason=reason)


def fetch_leaderboard_rows(db: Session) -> dict:
    """Build ranking data for all active participants. No pagination or custom sort."""
    now = utcnow()
    published = db.execute(
        select(Challenge).where(Challenge.status == ChallengeStatus.PUBLISHED).order_by(Challenge.created_at.asc())
    ).scalars().all()
    published_ids = {challenge.id for challenge in published}
    max_available = _decimal(sum(challenge.max_marks for challenge in published))

    participants = db.execute(
        select(Participant).join(User, Participant.user_id == User.id).where(User.is_active.is_(True))
    ).scalars().all()

    score_rows = []
    if published_ids:
        score_rows = db.execute(
            select(ChallengeScore, Submission.submitted_at)
            .join(Submission, ChallengeScore.submission_id == Submission.id)
            .where(ChallengeScore.challenge_id.in_(published_ids))
        ).all()
    scores_by_participant: dict = {}
    for score, submitted_at in score_rows:
        if score.challenge_id not in published_ids:
            continue
        scores_by_participant.setdefault(score.participant_id, []).append((score, submitted_at))

    submission_stats = db.execute(
        select(
            Submission.participant_id,
            func.count(Submission.id),
            func.max(Submission.submitted_at),
        ).group_by(Submission.participant_id)
    ).all()
    activity = {pid: (int(count), last_at) for pid, count, last_at in submission_stats}

    rows: list[dict] = []
    for participant in participants:
        scored = scores_by_participant.get(participant.id, [])
        total = _round(sum((_decimal(score.score) for score, _ in scored), Decimal("0")))
        evidence = _round(sum((_decimal(score.evidence_score) for score, _ in scored), Decimal("0")))
        geo = _round(sum((_decimal(score.geo_accuracy_score) for score, _ in scored), Decimal("0")))
        percentage = _round((total / max_available) * Decimal("100")) if max_available > 0 else Decimal("0.00")
        completed = len(scored)
        tie_times = [as_utc(submitted_at) or MAX_TIME for _, submitted_at in scored]
        tie_time = min(tie_times) if tie_times else None
        submission_count, last_submission = activity.get(participant.id, (0, None))
        if published and completed == len(published):
            eval_status = "Complete"
        elif submission_count > 0:
            eval_status = "In Progress"
        else:
            eval_status = "Not Started"
        rows.append(
            {
                "participant_id": participant.id,
                "participant_code": participant.participant_code,
                "participant_name": participant.user.full_name if participant.user else "",
                "college": participant.college,
                "total_score": total,
                "evidence_score": evidence,
                "geo_accuracy_score": geo,
                "max_available": max_available,
                "percentage": percentage,
                "challenges_completed": completed,
                "evaluation_status": eval_status,
                "last_submission_at": as_utc(last_submission) if last_submission else None,
                "tie_time": tie_time,
            }
        )
    # Official ranking rules: score, evidence, geographical accuracy, earlier valid submission time.
    rows.sort(
        key=lambda row: (
            -row["total_score"],
            -row["evidence_score"],
            -row["geo_accuracy_score"],
            row["tie_time"] or MAX_TIME,
            row["participant_code"],
        )
    )
    for index, row in enumerate(rows, start=1):
        row["rank"] = index
    return {
        "rows": rows,
        "max_available": max_available,
        "total_published_challenges": len(published),
        "generated_at": now,
    }


def sort_leaderboard_rows(rows: list[dict], sort: str, order: str) -> list[dict]:
    allowed = {
        "rank": "rank",
        "participant_code": "participant_code",
        "participant_name": "participant_name",
        "college": "college",
        "total_score": "total_score",
        "percentage": "percentage",
        "challenges_completed": "challenges_completed",
        "evaluation_status": "evaluation_status",
        "last_submission_at": "last_submission_at",
        "evidence_score": "evidence_score",
        "geo_accuracy_score": "geo_accuracy_score",
    }
    field = allowed.get(sort, "rank")
    reverse = order.lower() == "desc"
    if field == "rank":
        reverse = order.lower() == "desc"

    def key(row: dict):
        value = row.get(field)
        if field == "last_submission_at":
            return value or (MIN_TIME if reverse else MAX_TIME)
        if isinstance(value, str):
            return value.lower()
        return value if value is not None else Decimal("0")

    return sorted(rows, key=key, reverse=reverse)


def serialise_leaderboard_row(row: dict) -> dict:
    return {
        "rank": row["rank"],
        "participant_id": row["participant_id"],
        "participant_code": row["participant_code"],
        "participant_name": row["participant_name"],
        "college": row["college"],
        "total_score": float(row["total_score"]),
        "max_available": float(row["max_available"]),
        "percentage": float(row["percentage"]),
        "challenges_completed": row["challenges_completed"],
        "evaluation_status": row["evaluation_status"],
        "last_submission_at": row["last_submission_at"],
        "evidence_score": float(row["evidence_score"]),
        "geo_accuracy_score": float(row["geo_accuracy_score"]),
    }


def participant_score_summary(db: Session, participant: Participant) -> dict:
    data = fetch_leaderboard_rows(db)
    for row in data["rows"]:
        if row["participant_id"] == participant.id:
            return {
                "total_score": _decimal(row["total_score"]),
                "max_available": _decimal(row["max_available"]),
                "percentage": _decimal(row["percentage"]),
                "challenges_completed": row["challenges_completed"],
            }
    return {"total_score": Decimal("0"), "max_available": data["max_available"], "percentage": Decimal("0.00"), "challenges_completed": 0}


def participant_challenge_scores(db: Session, participant_id) -> dict:
    rows = db.execute(
        select(ChallengeScore).where(ChallengeScore.participant_id == participant_id)
    ).scalars().all()
    return {row.challenge_id: row for row in rows}
