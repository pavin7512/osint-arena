from __future__ import annotations

import uuid
from datetime import datetime
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator, model_validator

from app.models import SubmissionStatus
from app.schemas.competition import CompetitionOut


def validate_http_url(value: str) -> str:
    value = (value or "").strip()
    if not value:
        raise ValueError("URL is required.")
    if len(value) > 2048:
        raise ValueError("URL must not exceed 2048 characters.")
    if any(ch.isspace() for ch in value):
        raise ValueError("URL must not contain spaces.")
    try:
        parts = urlsplit(value)
    except ValueError as exc:
        raise ValueError("Invalid URL format.") from exc
    if parts.scheme.lower() not in {"http", "https"}:
        raise ValueError("Only http:// and https:// URLs are allowed.")
    hostname = parts.hostname
    if not parts.netloc or not hostname or "." not in hostname:
        raise ValueError("URL must include a valid public host.")
    if any(ord(ch) < 33 or ord(ch) == 127 for ch in value):
        raise ValueError("URL contains invalid control characters.")
    return value


class AnswerInput(BaseModel):
    question_id: uuid.UUID
    answer_text: str = Field(min_length=1, max_length=5000)

    @field_validator("answer_text")
    @classmethod
    def _strip_answer(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Answer text must not be blank.")
        return value


class EvidenceInput(BaseModel):
    source_url: str = Field(min_length=8, max_length=2048)
    source_description: str = Field(min_length=2, max_length=300)
    question_id: uuid.UUID | None = None
    notes: str | None = Field(default=None, max_length=1000)

    @field_validator("source_url")
    @classmethod
    def _check_url(cls, value: str) -> str:
        return validate_http_url(value)

    @field_validator("source_description")
    @classmethod
    def _strip_description(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 2:
            raise ValueError("Source description must be at least 2 characters.")
        return value

    @field_validator("notes")
    @classmethod
    def _strip_notes(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None


class SubmitRequest(BaseModel):
    challenge_id: uuid.UUID
    answers: list[AnswerInput] = Field(default_factory=list, max_length=50)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    evidence: list[EvidenceInput] = Field(min_length=1, max_length=20)
    methodology: str = Field(min_length=10, max_length=5000)

    @field_validator("methodology")
    @classmethod
    def _strip_methodology(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 10:
            raise ValueError("Investigation methodology must be at least 10 characters.")
        return value

    @model_validator(mode="after")
    def _check_consistency(self) -> "SubmitRequest":
        question_ids = [answer.question_id for answer in self.answers]
        if len(question_ids) != len(set(question_ids)):
            raise ValueError("Each question can only be answered once per submission.")
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Provide both latitude and longitude, or neither.")
        return self


class AnswerOut(BaseModel):
    id: uuid.UUID
    question_id: uuid.UUID
    question_prompt: str
    answer_text: str


class AnswerReviewOut(AnswerOut):
    question_type: str
    official_answer: str | None = None


class EvidenceOut(BaseModel):
    id: uuid.UUID
    source_url: str
    source_description: str
    question_id: uuid.UUID | None = None
    notes: str | None = None


class SubmissionParticipantOut(BaseModel):
    id: uuid.UUID
    challenge_id: uuid.UUID
    challenge_title: str
    attempt_number: int
    status: SubmissionStatus
    submitted_at: datetime
    latitude: float | None
    longitude: float | None
    methodology: str
    answers: list[AnswerOut]
    evidence: list[EvidenceOut]
    score_released: bool = False
    final_score: float | None = None
    max_marks: int
    criteria_scores: dict[str, float] | None = None
    judge_comments: str | None = None
    finalized_at: datetime | None = None


class ParticipantSubmissionListResponse(BaseModel):
    items: list[SubmissionParticipantOut]
    total: int
    page: int
    page_size: int


class ParticipantDashboardStats(BaseModel):
    available_challenges: int
    attempts_submitted: int
    challenges_attempted: int
    pending_evaluations: int


class ParticipantDashboardResponse(BaseModel):
    participant_code: str
    full_name: str
    college: str
    competition: CompetitionOut
    results_visible: bool
    total_score: float | None = None
    max_available: float = 0
    percentage: float | None = None
    stats: ParticipantDashboardStats
    challenges: list[dict]
    recent_submissions: list[SubmissionParticipantOut]


class ResultChallengeOut(BaseModel):
    challenge_id: uuid.UUID
    title: str
    max_marks: int
    best_score: float | None = None
    percentage: float | None = None
    selected_attempt: int | None = None
    submission_id: uuid.UUID | None = None
    evidence_score: float | None = None
    geo_accuracy_score: float | None = None
    submitted_at: datetime | None = None
    finalized_at: datetime | None = None


class ParticipantResultsResponse(BaseModel):
    visible: bool
    message: str | None = None
    participant_code: str
    total_score: float | None = None
    max_available: float = 0
    percentage: float | None = None
    challenges: list[ResultChallengeOut] = Field(default_factory=list)
