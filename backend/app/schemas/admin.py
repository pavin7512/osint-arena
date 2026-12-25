from __future__ import annotations

import re
import uuid
from datetime import datetime

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.models import Difficulty, EvaluationStatus, SubmissionStatus
from app.schemas.competition import CompetitionOut
from app.schemas.evaluation import EvaluationOut
from app.schemas.submission import AnswerReviewOut, EvidenceOut

USERNAME_PATTERN = re.compile(r"^[a-zA-Z0-9._-]{3,32}$")
USERNAME_REQUIREMENT = "Username must be 3 to 32 characters and use only letters, numbers, dots, underscores or hyphens."


def normalise_username(value: str) -> str:
    value = value.strip().lower()
    if not USERNAME_PATTERN.fullmatch(value):
        raise ValueError(USERNAME_REQUIREMENT)
    return value


def normalise_name(value: str) -> str:
    value = " ".join(value.split())
    if len(value) < 2 or len(value) > 150:
        raise ValueError("Full name must be between 2 and 150 characters.")
    return value


def normalise_college(value: str) -> str:
    value = " ".join(value.split())
    if len(value) < 2 or len(value) > 180:
        raise ValueError("College name must be between 2 and 180 characters.")
    return value


class _AccountFields(BaseModel):
    full_name: str = Field(min_length=2, max_length=150)
    email: EmailStr
    username: str = Field(min_length=3, max_length=32)
    password: str | None = Field(default=None, min_length=10, max_length=128)

    @field_validator("full_name")
    @classmethod
    def _name(cls, value: str) -> str:
        return normalise_name(value)

    @field_validator("username")
    @classmethod
    def _username(cls, value: str) -> str:
        return normalise_username(value)

    @field_validator("email")
    @classmethod
    def _email(cls, value: EmailStr) -> str:
        return str(value).strip().lower()


class ParticipantCreate(_AccountFields):
    college: str = Field(min_length=2, max_length=180)
    department: str | None = Field(default=None, max_length=150)
    year_of_study: int | None = Field(default=None, ge=1, le=7)
    phone: str | None = Field(default=None, max_length=30)

    @field_validator("college")
    @classmethod
    def _college(cls, value: str) -> str:
        return normalise_college(value)

    @field_validator("department", "phone")
    @classmethod
    def _optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None


class ParticipantUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=150)
    email: EmailStr | None = None
    username: str | None = Field(default=None, min_length=3, max_length=32)
    college: str | None = Field(default=None, min_length=2, max_length=180)
    department: str | None = Field(default=None, max_length=150)
    year_of_study: int | None = Field(default=None, ge=1, le=7)
    phone: str | None = Field(default=None, max_length=30)
    is_active: bool | None = None

    @field_validator("full_name")
    @classmethod
    def _name(cls, value: str | None) -> str | None:
        return normalise_name(value) if value is not None else None

    @field_validator("email")
    @classmethod
    def _email(cls, value: EmailStr | None) -> str | None:
        return str(value).strip().lower() if value is not None else None

    @field_validator("username")
    @classmethod
    def _username(cls, value: str | None) -> str | None:
        return normalise_username(value) if value is not None else None

    @field_validator("college")
    @classmethod
    def _college(cls, value: str | None) -> str | None:
        return normalise_college(value) if value is not None else None

    @field_validator("department", "phone")
    @classmethod
    def _optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None


class ParticipantOut(BaseModel):
    id: uuid.UUID
    participant_code: str
    full_name: str
    email: str
    username: str
    college: str
    department: str | None
    year_of_study: int | None
    phone: str | None
    is_active: bool
    must_change_password: bool
    submission_count: int = 0
    created_at: datetime
    updated_at: datetime


class ParticipantCreateResponse(BaseModel):
    participant: ParticipantOut
    temporary_password: str | None = None
    message: str


class ParticipantListResponse(BaseModel):
    items: list[ParticipantOut]
    total: int
    page: int
    page_size: int


class JudgeCreate(_AccountFields):
    designation: str | None = Field(default=None, max_length=150)
    organization: str | None = Field(default=None, max_length=180)

    @field_validator("designation", "organization")
    @classmethod
    def _optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None


class JudgeUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=150)
    email: EmailStr | None = None
    username: str | None = Field(default=None, min_length=3, max_length=32)
    designation: str | None = Field(default=None, max_length=150)
    organization: str | None = Field(default=None, max_length=180)
    is_active: bool | None = None

    @field_validator("full_name")
    @classmethod
    def _name(cls, value: str | None) -> str | None:
        return normalise_name(value) if value is not None else None

    @field_validator("email")
    @classmethod
    def _email(cls, value: EmailStr | None) -> str | None:
        return str(value).strip().lower() if value is not None else None

    @field_validator("username")
    @classmethod
    def _username(cls, value: str | None) -> str | None:
        return normalise_username(value) if value is not None else None

    @field_validator("designation", "organization")
    @classmethod
    def _optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None


class JudgeOut(BaseModel):
    id: uuid.UUID
    full_name: str
    email: str
    username: str
    designation: str | None
    organization: str | None
    is_active: bool
    must_change_password: bool
    completed_evaluations: int = 0
    created_at: datetime
    updated_at: datetime


class JudgeCreateResponse(BaseModel):
    judge: JudgeOut
    temporary_password: str | None = None
    message: str


class JudgeListResponse(BaseModel):
    items: list[JudgeOut]
    total: int
    page: int
    page_size: int


class ResetPasswordResponse(BaseModel):
    temporary_password: str
    message: str


class AdminSubmissionSummary(BaseModel):
    id: uuid.UUID
    participant_id: uuid.UUID
    participant_code: str
    participant_name: str
    college: str
    challenge_id: uuid.UUID
    challenge_title: str
    attempt_number: int
    status: SubmissionStatus
    submitted_at: datetime
    evaluation_count: int = 0
    completed_evaluation_count: int = 0
    finalized_evaluation_id: uuid.UUID | None = None
    final_score: float | None = None
    is_suspicious: bool = False
    finalized_at: datetime | None = None


class AdminSubmissionListResponse(BaseModel):
    items: list[AdminSubmissionSummary]
    total: int
    page: int
    page_size: int


class AdminSubmissionDetail(BaseModel):
    id: uuid.UUID
    participant_id: uuid.UUID
    participant_code: str
    participant_name: str
    college: str
    challenge_id: uuid.UUID
    challenge_title: str
    attempt_number: int
    status: SubmissionStatus
    submitted_at: datetime
    latitude: float | None
    longitude: float | None
    methodology: str
    answers: list[AnswerReviewOut]
    evidence: list[EvidenceOut]
    image_url: str | None = None
    official_answer_key: str
    evaluation_criteria: list[dict]
    max_marks: int
    evaluations: list[EvaluationOut]
    finalized_evaluation_id: uuid.UUID | None = None
    finalized_at: datetime | None = None
    rejected_reason: str | None = None


class DashboardResponse(BaseModel):
    total_participants: int
    active_participants: int
    total_judges: int
    active_judges: int
    total_challenges: int
    published_challenges: int
    total_submissions: int
    pending_evaluations: int
    completed_evaluations: int
    rejected_submissions: int
    suspicious_evaluations: int
    competition: CompetitionOut
    recent_submissions: list[AdminSubmissionSummary]


class LeaderboardEntry(BaseModel):
    rank: int
    participant_id: uuid.UUID
    participant_code: str
    participant_name: str
    college: str
    total_score: float
    max_available: float
    percentage: float
    challenges_completed: int
    evaluation_status: str
    last_submission_at: datetime | None = None
    evidence_score: float = 0
    geo_accuracy_score: float = 0


class LeaderboardResponse(BaseModel):
    entries: list[LeaderboardEntry]
    total: int
    page: int
    page_size: int
    max_available: float
    total_published_challenges: int
    generated_at: datetime


class ChallengeReportItem(BaseModel):
    challenge_id: uuid.UUID
    title: str
    status: str
    difficulty: Difficulty
    category: str
    max_marks: int
    submissions: int
    participants_attempted: int
    finalized_submissions: int
    average_score: float | None = None
    highest_score: float | None = None


class ScoreBucket(BaseModel):
    label: str
    count: int


class ReportsResponse(BaseModel):
    competition: CompetitionOut
    participants_registered: int
    participants_with_submissions: int
    participation_rate: float
    total_submissions: int
    pending_submissions: int
    evaluated_submissions: int
    rejected_submissions: int
    evaluation_completion_rate: float
    total_evaluations: int
    completed_evaluations: int
    challenges: list[ChallengeReportItem]
    score_distribution: list[ScoreBucket]
    generated_at: datetime


class AuditLogOut(BaseModel):
    id: uuid.UUID
    actor_user_id: uuid.UUID | None
    actor_name: str | None = None
    actor_role: str | None
    action: str
    entity_type: str
    entity_id: str | None
    details: dict
    ip_address: str | None
    created_at: datetime


class AuditLogListResponse(BaseModel):
    items: list[AuditLogOut]
    total: int
    page: int
    page_size: int
    actions: list[str]


class PlatformSettingsOut(BaseModel):
    participant_id_year: int
    results_visible: bool
    admin_name: str
    admin_email: str
    admin_username: str


class PlatformSettingsUpdate(BaseModel):
    participant_id_year: int | None = Field(default=None, ge=2020, le=2100)
    results_visible: bool | None = None
