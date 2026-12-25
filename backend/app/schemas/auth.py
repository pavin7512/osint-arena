from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from app.models import Role


class LoginRequest(BaseModel):
    identifier: str = Field(min_length=3, max_length=254, description="Email address or username")
    password: str = Field(min_length=1, max_length=128)

    @field_validator("identifier")
    @classmethod
    def _strip_identifier(cls, value: str) -> str:
        return value.strip()


class CurrentUser(BaseModel):
    id: uuid.UUID
    email: str
    username: str
    full_name: str
    role: Role
    is_active: bool
    must_change_password: bool
    participant_code: str | None = None
    college: str | None = None
    designation: str | None = None
    organization: str | None = None
    last_login_at: datetime | None = None


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: CurrentUser


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=10, max_length=128)


class ChangePasswordResponse(BaseModel):
    message: str
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: CurrentUser
