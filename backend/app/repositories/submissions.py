"""Submission queries used by participant and judge services."""
from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Submission


def attempt_count(db: Session, participant_id: uuid.UUID, challenge_id: uuid.UUID) -> int:
    return int(
        db.execute(
            select(func.count()).select_from(Submission).where(
                Submission.participant_id == participant_id,
                Submission.challenge_id == challenge_id,
            )
        ).scalar_one()
    )


def next_attempt_number(db: Session, participant_id: uuid.UUID, challenge_id: uuid.UUID) -> int:
    highest = db.execute(
        select(func.max(Submission.attempt_number)).where(
            Submission.participant_id == participant_id,
            Submission.challenge_id == challenge_id,
        )
    ).scalar_one_or_none()
    return int(highest or 0) + 1


def latest_submission(db: Session, participant_id: uuid.UUID, challenge_id: uuid.UUID) -> Submission | None:
    return db.execute(
        select(Submission)
        .where(Submission.participant_id == participant_id, Submission.challenge_id == challenge_id)
        .order_by(Submission.attempt_number.desc())
        .limit(1)
    ).scalars().first()
