from __future__ import annotations

import copy
import re
import uuid
from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from app.models import ChallengeCategory, ChallengeStatus, Difficulty, QuestionType

RUBRIC_KEYS = (
    "correct_identification",
    "geographical_accuracy",
    "evidence_verification",
    "investigation_methodology",
    "time_management",
    "submission_quality",
)

DEFAULT_RUBRIC: list[dict] = [
    {
        "key": "correct_identification",
        "label": "Correct identification",
        "max_marks": 25,
        "description": "Accuracy of the identified place, building, landmark and organisation.",
    },
    {
        "key": "geographical_accuracy",
        "label": "Geographical accuracy",
        "max_marks": 25,
        "description": "Accuracy of coordinates, city, state and country.",
    },
    {
        "key": "evidence_verification",
        "label": "Evidence verification",
        "max_marks": 20,
        "description": "Quality and relevance of supporting public sources.",
    },
    {
        "key": "investigation_methodology",
        "label": "Investigation methodology",
        "max_marks": 15,
        "description": "Clarity and soundness of the OSINT process described.",
    },
    {
        "key": "time_management",
        "label": "Time management",
        "max_marks": 10,
        "description": "Efficiency of the attempt relative to the difficulty.",
    },
    {
        "key": "submission_quality",
        "label": "Submission quality",
        "max_marks": 5,
        "description": "Clarity, completeness and presentation of the submission.",
    },
]


def default_rubric() -> list[dict]:
    return copy.deepcopy(DEFAULT_RUBRIC)


def validate_rubric(criteria: list[dict], max_marks: int) -> list[dict]:
    """Validate structure, unique keys and total marks of a rubric."""
    if not criteria:
        raise ValueError("Evaluation criteria are required.")
    if len(criteria) > 12:
        raise ValueError("A rubric can contain at most 12 criteria.")
    seen: set[str] = set()
    cleaned: list[dict] = []
    total = 0
    for index, item in enumerate(criteria, start=1):
        key = str(item.get("key", "")).strip()
        label = str(item.get("label", "")).strip()
        description = str(item.get("description", "") or "").strip()
        if not re.fullmatch(r"[a-z][a-z0-9_]{1,39}", key):
            raise ValueError(f"Criterion {index} has an invalid key. Use lowercase letters, numbers and underscores.")
        if key in seen:
            raise ValueError(f"Duplicate rubric criterion key: {key}")
        if not label or len(label) > 80:
            raise ValueError(f"Criterion {index} must have a label of 1 to 80 characters.")
        marks = item.get("max_marks")
        if isinstance(marks, bool) or not isinstance(marks, (int, float)) or int(marks) != marks:
            raise ValueError(f"Criterion '{label}' must have a whole-number maximum mark.")
        marks = int(marks)
        if marks < 0 or marks > 10000:
            raise ValueError(f"Criterion '{label}' maximum marks must be between 0 and 10000.")
        if description and len(description) > 300:
            raise ValueError(f"Criterion '{label}' description is too long (maximum 300 characters).")
        seen.add(key)
        total += marks
        cleaned.append({"key": key, "label": label, "max_marks": marks, "description": description})
    if total != max_marks:
        raise ValueError(f"The rubric must add up to the challenge maximum marks ({max_marks}). Current total: {total}.")
    return cleaned


class RubricCriterion(BaseModel):
    key: str = Field(min_length=2, max_length=40)
    label: str = Field(min_length=1, max_length=80)
    max_marks: int = Field(ge=0, le=10000)
    description: str = Field(default="", max_length=300)


class QuestionInput(BaseModel):
    id: uuid.UUID | None = None
    prompt: str = Field(min_length=3, max_length=1000)
    question_type: QuestionType = QuestionType.TEXT
    required: bool = True
    official_answer: str | None = Field(default=None, max_length=4000)

    @field_validator("prompt")
    @classmethod
    def _strip_prompt(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 3:
            raise ValueError("Question prompt must be at least 3 characters.")
        return value

    @field_validator("official_answer")
    @classmethod
    def _strip_answer(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None


class QuestionAdminOut(BaseModel):
    id: uuid.UUID
    prompt: str
    question_type: QuestionType
    required: bool
    order_index: int
    official_answer: str | None = None


class QuestionParticipantOut(BaseModel):
    id: uuid.UUID
    prompt: str
    question_type: QuestionType
    required: bool
    order_index: int


class ChallengeAdminOut(BaseModel):
    id: uuid.UUID
    title: str
    description: str
    difficulty: Difficulty
    category: ChallengeCategory
    category_label: str
    max_marks: int
    status: ChallengeStatus
    hints: list[str]
    image_url: str | None = None
    image_filename: str
    image_mime: str
    image_size: int
    image_sanitized: bool
    official_answer_key: str
    evaluation_criteria: list[dict]
    created_at: datetime
    updated_at: datetime
    published_at: datetime | None
    archived_at: datetime | None
    questions: list[QuestionAdminOut]
    submission_count: int = 0


class ChallengeAdminListResponse(BaseModel):
    items: list[ChallengeAdminOut]
    total: int
    page: int
    page_size: int


class ParticipantChallengeSummary(BaseModel):
    id: uuid.UUID
    title: str
    description: str
    difficulty: Difficulty
    category: ChallengeCategory
    category_label: str
    max_marks: int
    image_url: str | None = None
    attempt_count: int = 0
    latest_status: str | None = None
    best_score: float | None = None
    score_released: bool = False
    evaluation_status: str = "Not attempted"


class ParticipantChallengeListResponse(BaseModel):
    items: list[ParticipantChallengeSummary]
    total: int
    competition_status: str
    is_open: bool


class ParticipantChallengeDetail(BaseModel):
    id: uuid.UUID
    title: str
    description: str
    difficulty: Difficulty
    category: ChallengeCategory
    category_label: str
    max_marks: int
    hints: list[str]
    image_url: str | None = None
    image_filename: str
    questions: list[QuestionParticipantOut]
    attempt_count: int
    competition_status: str
    can_submit: bool
    server_time: datetime
    remaining_seconds: int
    published_at: datetime | None
