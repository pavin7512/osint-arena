"""Account creation, participant IDs, and authentication helpers."""
from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone

from fastapi import HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import (
    generate_temporary_password,
    hash_password,
    validate_password_strength,
)
from app.models import (
    CompetitionSettings,
    Judge,
    Participant,
    Role,
    User,
)
from app.schemas.admin import (
    JudgeCreate,
    ParticipantCreate,
    normalise_college,
    normalise_name,
    normalise_username,
)
from app.schemas.auth import ChangePasswordRequest, CurrentUser, TokenResponse
from app.core.security import create_access_token, verify_password
from app.services.audit import log_audit

# Valid Argon2id hash used only to equalise work for unknown identifiers.
_DUMMY_PASSWORD_HASH = hash_password("TimingEqualisation#Value2026")


def current_user_payload(user: User) -> CurrentUser:
    participant = user.participant
    judge = user.judge
    return CurrentUser(
        id=user.id,
        email=user.email,
        username=user.username,
        full_name=user.full_name,
        role=user.role,
        is_active=user.is_active,
        must_change_password=user.must_change_password,
        participant_code=participant.participant_code if participant else None,
        college=participant.college if participant else None,
        designation=judge.designation if judge else None,
        organization=judge.organization if judge else None,
        last_login_at=user.last_login_at,
    )


def token_response(user: User) -> TokenResponse:
    token, expires_in = create_access_token(str(user.id), user.role.value, user.token_version)
    return TokenResponse(access_token=token, expires_in=expires_in, user=current_user_payload(user))


def _validate_optional_password(password: str | None, context: list[str]) -> tuple[str | None, str | None]:
    """Return (password_to_hash, plaintext_to_return_once)."""
    if password:
        try:
            validate_password_strength(password, context)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        return hash_password(password), None
    temp = generate_temporary_password()
    return hash_password(temp), temp


def _check_identity_available(
    db: Session, email: str, username: str, exclude_user_id: uuid.UUID | None = None
) -> None:
    query = select(User).where((func.lower(User.email) == email.lower()) | (func.lower(User.username) == username.lower()))
    existing = db.execute(query).scalars().first()
    if existing and existing.id != exclude_user_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email address or username already exists.",
        )


def next_participant_code(db: Session, year: int) -> str:
    prefix = f"POA-{year}-"
    codes = db.execute(
        select(Participant.participant_code).where(Participant.participant_code.like(f"{prefix}%"))
    ).scalars().all()
    highest = 0
    for code in codes:
        suffix = code[len(prefix):]
        if suffix.isdigit():
            highest = max(highest, int(suffix))
    return f"{prefix}{highest + 1:03d}"


def create_admin_account(
    db: Session,
    *,
    email: str,
    username: str,
    full_name: str,
    password: str,
    must_change_password: bool = False,
    request: Request | None = None,
) -> User:
    email = email.strip().lower()
    username = normalise_username(username)
    full_name = normalise_name(full_name)
    _check_identity_available(db, email, username)
    try:
        validate_password_strength(password, [email, username, *full_name.split()])
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    user = User(
        email=email,
        username=username,
        full_name=full_name,
        password_hash=hash_password(password),
        role=Role.ADMIN,
        is_active=True,
        must_change_password=must_change_password,
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="An account with this email or username already exists.") from exc
    log_audit(db, user, "ADMIN_ACCOUNT_CREATED", "user", user.id, {"email": email, "username": username}, request)
    db.commit()
    db.refresh(user)
    return user


def create_participant_account(
    db: Session,
    payload: ParticipantCreate,
    actor: User,
    request: Request | None = None,
) -> tuple[Participant, str | None]:
    _check_identity_available(db, str(payload.email), payload.username)
    # Lock the singleton row so sequential participant codes remain unique under concurrent requests.
    comp = db.execute(select(CompetitionSettings).where(CompetitionSettings.id == 1).with_for_update()).scalar_one_or_none()
    if comp is None:
        comp = CompetitionSettings(id=1, participant_id_year=datetime.now(timezone.utc).year)
        db.add(comp)
        db.flush()
    current_count = int(db.execute(select(func.count()).select_from(Participant)).scalar_one())
    if current_count >= comp.max_participants:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"The maximum number of participants ({comp.max_participants}) has been reached. Increase the limit in Competition Settings.",
        )
    context = [str(payload.email), payload.username, *payload.full_name.split()]
    password_hash, temp_password = _validate_optional_password(payload.password, context)
    code = next_participant_code(db, comp.participant_id_year)
    user = User(
        email=str(payload.email),
        username=payload.username,
        full_name=payload.full_name,
        password_hash=password_hash,
        role=Role.PARTICIPANT,
        is_active=True,
        must_change_password=True,
    )
    db.add(user)
    db.flush()
    participant = Participant(
        user_id=user.id,
        participant_code=code,
        college=payload.college,
        department=payload.department,
        year_of_study=payload.year_of_study,
        phone=payload.phone,
        created_by=actor.id,
    )
    db.add(participant)
    try:
        db.flush()
        log_audit(
            db, actor, "PARTICIPANT_CREATED", "participant", participant.id,
            {"participant_code": code, "email": user.email, "college": participant.college}, request,
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Could not create the participant. The email, username or participant ID already exists.") from exc
    db.refresh(participant)
    # Ensure relationships used by the response are loaded.
    participant.user = user
    return participant, temp_password


def create_judge_account(
    db: Session,
    payload: JudgeCreate,
    actor: User,
    request: Request | None = None,
) -> tuple[Judge, str | None]:
    _check_identity_available(db, str(payload.email), payload.username)
    context = [str(payload.email), payload.username, *payload.full_name.split()]
    password_hash, temp_password = _validate_optional_password(payload.password, context)
    user = User(
        email=str(payload.email),
        username=payload.username,
        full_name=payload.full_name,
        password_hash=password_hash,
        role=Role.JUDGE,
        is_active=True,
        must_change_password=True,
    )
    db.add(user)
    db.flush()
    judge = Judge(
        user_id=user.id,
        designation=payload.designation,
        organization=payload.organization,
        created_by=actor.id,
    )
    db.add(judge)
    try:
        db.flush()
        log_audit(
            db, actor, "JUDGE_CREATED", "judge", judge.id,
            {"email": user.email, "username": user.username}, request,
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Could not create the judge. The email or username already exists.") from exc
    db.refresh(judge)
    judge.user = user
    return judge, temp_password


def reset_user_password(db: Session, user: User, actor: User, request: Request | None = None) -> str:
    temp_password = generate_temporary_password()
    user.password_hash = hash_password(temp_password)
    user.must_change_password = True
    user.token_version += 1
    log_audit(
        db, actor, "PASSWORD_RESET_BY_ADMIN", "user", user.id,
        {"target_username": user.username, "target_role": user.role.value}, request,
    )
    db.commit()
    return temp_password


def update_user_password(
    db: Session, user: User, payload: ChangePasswordRequest, request: Request | None = None
) -> tuple[str, int]:
    if not verify_password(user.password_hash, payload.current_password):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Current password is incorrect.")
    if payload.new_password == payload.current_password:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="New password must be different from the current password.")
    context = [user.email, user.username, *user.full_name.split()]
    try:
        validate_password_strength(payload.new_password, context)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    user.password_hash = hash_password(payload.new_password)
    user.must_change_password = False
    user.token_version += 1
    log_audit(db, user, "PASSWORD_CHANGED", "user", user.id, {}, request)
    db.commit()
    db.refresh(user)
    token, expires_in = create_access_token(str(user.id), user.role.value, user.token_version)
    return token, expires_in


def authenticate_user(db: Session, identifier: str, password: str) -> User | None:
    lookup = identifier.strip().lower()
    user = db.execute(
        select(User).where((func.lower(User.email) == lookup) | (func.lower(User.username) == lookup))
    ).scalars().first()
    if user is None:
        # Perform a real Argon2 verification to keep timing similar for unknown accounts.
        verify_password(_DUMMY_PASSWORD_HASH, password)
        return None
    if not verify_password(user.password_hash, password):
        return None
    return user
