"""User and profile queries."""
from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Judge, Participant, User


def find_user_by_identifier(db: Session, identifier: str) -> User | None:
    lookup = identifier.strip().lower()
    return db.execute(
        select(User).where((func.lower(User.email) == lookup) | (func.lower(User.username) == lookup))
    ).scalars().first()


def get_participant_by_user_id(db: Session, user_id: uuid.UUID) -> Participant | None:
    return db.execute(select(Participant).where(Participant.user_id == user_id)).scalars().first()


def get_judge_by_user_id(db: Session, user_id: uuid.UUID) -> Judge | None:
    return db.execute(select(Judge).where(Judge.user_id == user_id)).scalars().first()


def identity_exists(db: Session, email: str, username: str) -> bool:
    return db.execute(
        select(User.id).where(
            (func.lower(User.email) == email.strip().lower()) | (func.lower(User.username) == username.strip().lower())
        )
    ).first() is not None
