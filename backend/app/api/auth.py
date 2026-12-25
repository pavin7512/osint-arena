"""Authentication endpoints."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, Response, status

from app.core.dependencies import CurrentUserDep, DbDep
from app.core.rate_limit import login_rate_limiter
from app.core.security import hash_password, password_needs_rehash
from app.database.base import utcnow
from app.schemas.auth import (
    ChangePasswordRequest,
    ChangePasswordResponse,
    CurrentUser,
    LoginRequest,
    TokenResponse,
)
from app.schemas.common import MessageResponse
from app.services.audit import log_audit
from app.services.auth_service import (
    authenticate_user,
    current_user_payload,
    token_response,
    update_user_password,
)

router = APIRouter(prefix="/auth", tags=["Authentication"])


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, request: Request, db: DbDep) -> TokenResponse:
    ip = _client_ip(request)
    retry_after = login_rate_limiter.retry_after(ip, payload.identifier)
    if retry_after > 0:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many failed login attempts. Try again in {retry_after} seconds.",
            headers={"Retry-After": str(retry_after)},
        )
    user = authenticate_user(db, payload.identifier, payload.password)
    if user is None:
        login_rate_limiter.record_failure(ip, payload.identifier)
        log_audit(db, None, "LOGIN_FAILED", "user", None, {"identifier": payload.identifier[:120]}, request)
        db.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email/username or password.")
    if not user.is_active:
        log_audit(db, user, "LOGIN_BLOCKED_DISABLED", "user", user.id, {}, request)
        db.commit()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This account has been disabled. Contact the organizer.")
    login_rate_limiter.reset_identifier(ip, payload.identifier)
    user.last_login_at = utcnow()
    if password_needs_rehash(user.password_hash):
        user.password_hash = hash_password(payload.password)
    log_audit(db, user, "LOGIN_SUCCESS", "user", user.id, {"role": user.role.value}, request)
    db.commit()
    db.refresh(user)
    return token_response(user)


@router.post("/logout", response_model=MessageResponse)
def logout(user: CurrentUserDep, request: Request, db: DbDep) -> MessageResponse:
    user.token_version += 1
    log_audit(db, user, "LOGOUT", "user", user.id, {}, request)
    db.commit()
    return MessageResponse(message="You have been logged out.")


@router.get("/me", response_model=CurrentUser)
def me(user: CurrentUserDep) -> CurrentUser:
    return current_user_payload(user)


@router.post("/change-password", response_model=ChangePasswordResponse)
def change_password(payload: ChangePasswordRequest, request: Request, user: CurrentUserDep, db: DbDep) -> ChangePasswordResponse:
    token, expires_in = update_user_password(db, user, payload, request)
    db.refresh(user)
    return ChangePasswordResponse(
        message="Password changed successfully.",
        access_token=token,
        expires_in=expires_in,
        user=current_user_payload(user),
    )
