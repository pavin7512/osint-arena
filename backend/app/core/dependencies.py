"""Authentication and role-based authorization dependencies."""
from __future__ import annotations

import uuid
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.security import decode_access_token
from app.database.session import get_db
from app.models import Judge, Participant, Role, User

bearer_scheme = HTTPBearer(auto_error=False, description="JWT access token returned by /api/v1/auth/login")

# These endpoints stay available while a temporary password must be changed.
PASSWORD_CHANGE_ALLOWED_SUFFIXES = (
    "/auth/me",
    "/auth/change-password",
    "/auth/logout",
)


def _unauthorized(message: str = "Authentication required.") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=message,
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    db: Annotated[Session, Depends(get_db)],
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise _unauthorized("Authentication required.")
    try:
        payload = decode_access_token(credentials.credentials)
        user_id = uuid.UUID(str(payload.get("sub")))
    except (jwt.InvalidTokenError, ValueError, TypeError):
        raise _unauthorized("Your session is invalid or has expired. Log in again.")
    user = db.get(User, user_id)
    if user is None:
        raise _unauthorized("Your session is invalid or has expired. Log in again.")
    if int(payload.get("ver", -1)) != int(user.token_version):
        raise _unauthorized("Your session has ended. Log in again.")
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This account has been disabled. Contact the organizer.")
    if user.must_change_password and not request.url.path.endswith(PASSWORD_CHANGE_ALLOWED_SUFFIXES):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "PASSWORD_CHANGE_REQUIRED",
                "message": "You must change your temporary password before using the platform.",
            },
        )
    return user


CurrentUserDep = Annotated[User, Depends(get_current_user)]


def require_admin(user: CurrentUserDep) -> User:
    if user.role != Role.ADMIN:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Administrator access is required.")
    return user


def require_participant(user: CurrentUserDep) -> User:
    if user.role != Role.PARTICIPANT:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Participant access is required.")
    return user


def require_judge(user: CurrentUserDep) -> User:
    if user.role != Role.JUDGE:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Judge access is required.")
    return user


AdminDep = Annotated[User, Depends(require_admin)]
ParticipantUserDep = Annotated[User, Depends(require_participant)]
JudgeUserDep = Annotated[User, Depends(require_judge)]
DbDep = Annotated[Session, Depends(get_db)]


def get_participant_profile(user: ParticipantUserDep, db: DbDep) -> Participant:
    profile = user.participant
    if profile is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Participant profile not found.")
    return profile


def get_judge_profile(user: JudgeUserDep, db: DbDep) -> Judge:
    profile = user.judge
    if profile is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Judge profile not found.")
    return profile


ParticipantDep = Annotated[Participant, Depends(get_participant_profile)]
JudgeDep = Annotated[Judge, Depends(get_judge_profile)]
