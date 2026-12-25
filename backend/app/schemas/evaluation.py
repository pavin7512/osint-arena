from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from app.models import EvaluationStatus, SubmissionStatus
from app.schemas.submission import AnswerReviewOut, EvidenceOut


class EvaluationCreate(BaseModel):
    submission_id: uuid.UUID
    criteria_scores: dict[str, float] = Field(default_factory=dict)
    comments: str = Field(default="", max_length=5000)
    complete: bool = False
    is_suspicious: bool = False
    suspicious_reason: str | None = Field(default=None, max_length=2000)

    @field_validator("criteria_scores")
    @classmethod
    def _finite_scores(cls, value: dict[str, float]) -> dict[str, float]:
        for key, mark in value.items():
            if not isinstance(key, str) or len(key) > 60:
                raise ValueError("Invalid criterion key.")
            if mark != mark or mark in (float("inf"), float("-inf")):
                raise ValueError("Marks must be finite numbers.")
        return value

    @field_validator("comments", "suspicious_reason")
    @classmethod
    def _strip_optional(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None


class EvaluationUpdate(BaseModel):
    criteria_scores: dict[str, float] | None = None
    comments: str | None = Field(default=None, max_length=5000)
    complete: bool | None = None
    is_suspicious: bool | None = None
    suspicious_reason: str | None = Field(default=None, max_length=2000)

    @field_validator("criteria_scores")
    @classmethod
    def _finite_scores(cls, value: dict[str, float] | None) -> dict[str, float] | None:
        if value is None:
            return None
        for key, mark in value.items():
            if not isinstance(key, str) or len(key) > 60:
                raise ValueError("Invalid criterion key.")
            if mark != mark or mark in (float("inf"), float("-inf")):
                raise ValueError("Marks must be finite numbers.")
        return value

    @field_validator("comments", "suspicious_reason")
    @classmethod
    def _strip_optional(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None


class EvaluationOut(BaseModel):
    id: uuid.UUID
    submission_id: uuid.UUID
    judge_id: uuid.UUID
    judge_name: str
    criteria_scores: dict[str, float]
    total_score: float
    comments: str
    status: EvaluationStatus
    is_suspicious: bool
    suspicious_reason: str | None
    is_final: bool = False
    created_at: datetime
    updated_at: datetime


class FinalizeEvaluationRequest(BaseModel):
    evaluation_id: uuid.UUID


class RejectSubmissionRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=1000)

    @field_validator("reason")
    @classmethod
    def _strip_reason(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 3:
            raise ValueError("A rejection reason is required.")
        return value


class JudgeSubmissionSummary(BaseModel):
    id: uuid.UUID
    participant_code: str
    participant_name: str
    college: str
    challenge_id: uuid.UUID
    challenge_title: str
    attempt_number: int
    status: SubmissionStatus
    submitted_at: datetime
    my_evaluation_id: uuid.UUID | None = None
    my_evaluation_status: EvaluationStatus | None = None
    my_total_score: float | None = None
    is_final: bool = False
    finalized_at: datetime | None = None


class JudgeSubmissionListResponse(BaseModel):
    items: list[JudgeSubmissionSummary]
    total: int
    page: int
    page_size: int


class JudgeSubmissionDetail(BaseModel):
    id: uuid.UUID
    participant_code: str
    participant_name: str
    college: str
    challenge_id: uuid.UUID
    challenge_title: str
    challenge_description: str
    challenge_category: str
    challenge_difficulty: str
    category_label: str
    attempt_number: int
    status: SubmissionStatus
    submitted_at: datetime
    latitude: float | None
    longitude: float | None
    methodology: str
    answers: list[AnswerReviewOut]
    evidence: list[EvidenceOut]
    image_url: str | None = None
    hints: list[str]
    official_answer_key: str
    evaluation_criteria: list[dict]
    max_marks: int
    my_evaluation: EvaluationOut | None = None
    finalized: bool = False
    finalized_at: datetime | None = None
    can_evaluate: bool = True
    rejected_reason: str | None = None


class JudgeAssignedChallenge(BaseModel):
    challenge_id: uuid.UUID
    title: str
    submission_count: int
    pending_count: int
    finalized_count: int


class JudgeDashboardResponse(BaseModel):
    pending_submissions: int
    completed_evaluations: int
    draft_evaluations: int
    total_submissions: int
    submissions_evaluated_by_me: int
    assigned_challenges: list[JudgeAssignedChallenge]
    pending_queue: list[JudgeSubmissionSummary]


class JudgeEvaluationHistoryItem(BaseModel):
    id: uuid.UUID
    submission_id: uuid.UUID
    participant_code: str
    participant_name: str
    challenge_title: str
    attempt_number: int
    total_score: float
    status: EvaluationStatus
    is_suspicious: bool
    is_final: bool
    created_at: datetime
    updated_at: datetime


class JudgeEvaluationListResponse(BaseModel):
    items: list[JudgeEvaluationHistoryItem]
    total: int
    page: int
    page_size: int
