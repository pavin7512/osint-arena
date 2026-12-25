"""Participant-facing submission representation (never exposes official answers)."""
from __future__ import annotations

from sqlalchemy.orm import joinedload, selectinload

from app.models import Answer, Submission, SubmissionStatus
from app.schemas.submission import AnswerOut, EvidenceOut, SubmissionParticipantOut

SUBMISSION_PARTICIPANT_OPTIONS = (
    joinedload(Submission.challenge),
    selectinload(Submission.answers).joinedload(Answer.question),
    selectinload(Submission.evidence),
    joinedload(Submission.final_evaluation),
)


def participant_submission_out(submission: Submission, results_visible: bool) -> SubmissionParticipantOut:
    final_eval = submission.final_evaluation if submission.status == SubmissionStatus.EVALUATED else None
    released = bool(results_visible and final_eval is not None)
    answers = sorted(submission.answers, key=lambda item: item.question.order_index if item.question else 0)
    return SubmissionParticipantOut(
        id=submission.id,
        challenge_id=submission.challenge_id,
        challenge_title=submission.challenge.title if submission.challenge else "",
        attempt_number=submission.attempt_number,
        status=submission.status,
        submitted_at=submission.submitted_at,
        latitude=float(submission.latitude) if submission.latitude is not None else None,
        longitude=float(submission.longitude) if submission.longitude is not None else None,
        methodology=submission.methodology,
        answers=[
            AnswerOut(
                id=answer.id,
                question_id=answer.question_id,
                question_prompt=answer.question.prompt if answer.question else "",
                answer_text=answer.answer_text,
            )
            for answer in answers
        ],
        evidence=[
            EvidenceOut(
                id=item.id,
                source_url=item.source_url,
                source_description=item.source_description,
                question_id=item.question_id,
                notes=item.notes,
            )
            for item in submission.evidence
        ],
        score_released=released,
        final_score=float(final_eval.total_score) if released else None,
        max_marks=submission.challenge.max_marks if submission.challenge else 0,
        criteria_scores={str(k): float(v) for k, v in (final_eval.criteria_scores or {}).items()} if released else None,
        judge_comments=(final_eval.comments or None) if released else None,
        finalized_at=submission.finalized_at if released else None,
    )
