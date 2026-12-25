"""SQLAlchemy ORM models for PHOTO OSINT ARENA.

The competition is a single continuous session. There are no round or
elimination tables by design.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import Enum as PyEnum

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    Enum as SAEnum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, UTCDateTime, utcnow


# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------
class Role(str, PyEnum):
    ADMIN = "admin"
    PARTICIPANT = "participant"
    JUDGE = "judge"


class CompetitionStatus(str, PyEnum):
    DRAFT = "draft"
    READY = "ready"
    LIVE = "live"
    PAUSED = "paused"
    COMPLETED = "completed"


class Difficulty(str, PyEnum):
    EASY = "easy"
    MEDIUM = "medium"
    HARD = "hard"
    EXPERT = "expert"


class ChallengeCategory(str, PyEnum):
    LANDMARK_IDENTIFICATION = "landmark_identification"
    BUILDING_IDENTIFICATION = "building_identification"
    GEOLOCATION = "geolocation"
    IMAGE_METADATA = "image_metadata"
    REVERSE_IMAGE_INVESTIGATION = "reverse_image_investigation"
    GEOGRAPHIC_INTELLIGENCE = "geographic_intelligence"
    MULTI_CLUE_INVESTIGATION = "multi_clue_investigation"


CATEGORY_LABELS: dict[str, str] = {
    ChallengeCategory.LANDMARK_IDENTIFICATION.value: "Landmark Identification",
    ChallengeCategory.BUILDING_IDENTIFICATION.value: "Building Identification",
    ChallengeCategory.GEOLOCATION.value: "Geolocation",
    ChallengeCategory.IMAGE_METADATA.value: "Image Metadata",
    ChallengeCategory.REVERSE_IMAGE_INVESTIGATION.value: "Reverse Image Investigation",
    ChallengeCategory.GEOGRAPHIC_INTELLIGENCE.value: "Geographic Intelligence",
    ChallengeCategory.MULTI_CLUE_INVESTIGATION.value: "Multi-Clue Investigation",
}


class ChallengeStatus(str, PyEnum):
    DRAFT = "draft"
    PUBLISHED = "published"
    UNPUBLISHED = "unpublished"
    ARCHIVED = "archived"


class QuestionType(str, PyEnum):
    TEXT = "text"
    TEXTAREA = "textarea"
    URL = "url"
    NUMBER = "number"


class SubmissionStatus(str, PyEnum):
    SUBMITTED = "submitted"
    UNDER_REVIEW = "under_review"
    EVALUATED = "evaluated"
    REJECTED = "rejected"


class EvaluationStatus(str, PyEnum):
    DRAFT = "draft"
    COMPLETED = "completed"


def enum_column(enum_cls: type[PyEnum], length: int = 32):
    return SAEnum(
        enum_cls,
        native_enum=False,
        length=length,
        values_callable=lambda members: [member.value for member in members],
    )


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=utcnow, onupdate=utcnow
    )


# ---------------------------------------------------------------------------
# Identity and accounts
# ---------------------------------------------------------------------------
class User(TimestampMixin, Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(254), nullable=False, unique=True, index=True)
    username: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(150), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[Role] = mapped_column(enum_column(Role, 20), nullable=False, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    must_change_password: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    token_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    last_login_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    participant: Mapped["Participant | None"] = relationship(
        back_populates="user", uselist=False, cascade="all, delete-orphan", foreign_keys="Participant.user_id"
    )
    judge: Mapped["Judge | None"] = relationship(
        back_populates="user", uselist=False, cascade="all, delete-orphan", foreign_keys="Judge.user_id"
    )


class Participant(TimestampMixin, Base):
    __tablename__ = "participants"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True, index=True
    )
    participant_code: Mapped[str] = mapped_column(String(32), nullable=False, unique=True, index=True)
    college: Mapped[str] = mapped_column(String(180), nullable=False, index=True)
    department: Mapped[str | None] = mapped_column(String(150), nullable=True)
    year_of_study: Mapped[int | None] = mapped_column(Integer, nullable=True)
    phone: Mapped[str | None] = mapped_column(String(30), nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    user: Mapped[User] = relationship(back_populates="participant", foreign_keys=[user_id])
    submissions: Mapped[list["Submission"]] = relationship(back_populates="participant", cascade="all, delete-orphan")
    challenge_scores: Mapped[list["ChallengeScore"]] = relationship(
        back_populates="participant", cascade="all, delete-orphan"
    )


class Judge(TimestampMixin, Base):
    __tablename__ = "judges"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True, index=True
    )
    designation: Mapped[str | None] = mapped_column(String(150), nullable=True)
    organization: Mapped[str | None] = mapped_column(String(180), nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    user: Mapped[User] = relationship(back_populates="judge", foreign_keys=[user_id])
    evaluations: Mapped[list["Evaluation"]] = relationship(back_populates="judge", cascade="all, delete-orphan")


# ---------------------------------------------------------------------------
# Competition (single continuous session)
# ---------------------------------------------------------------------------
class CompetitionSettings(TimestampMixin, Base):
    __tablename__ = "competition_settings"
    __table_args__ = (CheckConstraint("id = 1", name="ck_competition_settings_singleton"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    name: Mapped[str] = mapped_column(
        String(200), nullable=False, default="PHOTO OSINT ARENA — Inter-College Competition"
    )
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    competition_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    scheduled_start_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    scheduled_end_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=120, server_default=text("120"))
    max_participants: Mapped[int] = mapped_column(Integer, nullable=False, default=200, server_default=text("200"))
    instructions: Mapped[str] = mapped_column(Text, nullable=False, default="")
    rules: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[CompetitionStatus] = mapped_column(
        enum_column(CompetitionStatus, 20), nullable=False, default=CompetitionStatus.DRAFT, server_default=text("'draft'")
    )
    participant_id_year: Mapped[int] = mapped_column(
        Integer, nullable=False, default=2026, server_default=text("2026")
    )
    results_visible: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    ends_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    paused_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)


# ---------------------------------------------------------------------------
# Challenges and questions
# ---------------------------------------------------------------------------
class Challenge(TimestampMixin, Base):
    __tablename__ = "challenges"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    difficulty: Mapped[Difficulty] = mapped_column(enum_column(Difficulty, 20), nullable=False, index=True)
    category: Mapped[ChallengeCategory] = mapped_column(
        enum_column(ChallengeCategory, 40), nullable=False, index=True
    )
    max_marks: Mapped[int] = mapped_column(Integer, nullable=False, default=100, server_default=text("100"))
    status: Mapped[ChallengeStatus] = mapped_column(
        enum_column(ChallengeStatus, 20), nullable=False, default=ChallengeStatus.DRAFT, server_default=text("'draft'"), index=True
    )
    hints: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    image_path: Mapped[str] = mapped_column(String(500), nullable=False)
    image_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    image_mime: Mapped[str] = mapped_column(String(64), nullable=False)
    image_size: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    image_sanitized: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    official_answer_key: Mapped[str] = mapped_column(Text, nullable=False, default="")
    evaluation_criteria: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    published_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    archived_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    questions: Mapped[list["Question"]] = relationship(
        back_populates="challenge",
        cascade="all, delete-orphan",
        order_by="Question.order_index",
    )
    submissions: Mapped[list["Submission"]] = relationship(back_populates="challenge")
    challenge_scores: Mapped[list["ChallengeScore"]] = relationship(back_populates="challenge")


class Question(Base):
    __tablename__ = "questions"
    __table_args__ = (Index("ix_questions_challenge_order", "challenge_id", "order_index"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    challenge_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("challenges.id", ondelete="CASCADE"), nullable=False, index=True
    )
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    question_type: Mapped[QuestionType] = mapped_column(
        enum_column(QuestionType, 20), nullable=False, default=QuestionType.TEXT
    )
    required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    order_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    official_answer: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)

    challenge: Mapped[Challenge] = relationship(back_populates="questions")
    answers: Mapped[list["Answer"]] = relationship(back_populates="question")


# ---------------------------------------------------------------------------
# Submissions, answers, evidence
# ---------------------------------------------------------------------------
class Submission(TimestampMixin, Base):
    __tablename__ = "submissions"
    __table_args__ = (
        UniqueConstraint("participant_id", "challenge_id", "attempt_number", name="uq_submission_attempt"),
        Index("ix_submissions_participant_challenge", "participant_id", "challenge_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    participant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("participants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    challenge_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("challenges.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)
    latitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6), nullable=True)
    longitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6), nullable=True)
    methodology: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[SubmissionStatus] = mapped_column(
        enum_column(SubmissionStatus, 20), nullable=False, default=SubmissionStatus.SUBMITTED, server_default=text("'submitted'")
    )
    submitted_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow, index=True)
    final_evaluation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("evaluations.id", name="fk_submissions_final_evaluation", ondelete="SET NULL", use_alter=True),
        nullable=True,
    )
    finalized_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    finalized_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    rejected_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    participant: Mapped[Participant] = relationship(back_populates="submissions")
    challenge: Mapped[Challenge] = relationship(back_populates="submissions")
    answers: Mapped[list["Answer"]] = relationship(back_populates="submission", cascade="all, delete-orphan")
    evidence: Mapped[list["Evidence"]] = relationship(back_populates="submission", cascade="all, delete-orphan")
    evaluations: Mapped[list["Evaluation"]] = relationship(
        back_populates="submission", foreign_keys="Evaluation.submission_id", cascade="all, delete-orphan"
    )
    final_evaluation: Mapped["Evaluation | None"] = relationship(
        foreign_keys=[final_evaluation_id], post_update=True
    )


class Answer(Base):
    __tablename__ = "answers"
    __table_args__ = (UniqueConstraint("submission_id", "question_id", name="uq_answer_submission_question"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    submission_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("submissions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    question_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("questions.id", ondelete="RESTRICT"), nullable=False
    )
    answer_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)

    submission: Mapped[Submission] = relationship(back_populates="answers")
    question: Mapped[Question] = relationship(back_populates="answers")


class Evidence(Base):
    __tablename__ = "evidence"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    submission_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("submissions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    source_description: Mapped[str] = mapped_column(String(300), nullable=False)
    question_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("questions.id", ondelete="SET NULL"), nullable=True
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)

    submission: Mapped[Submission] = relationship(back_populates="evidence")
    question: Mapped[Question | None] = relationship()


# ---------------------------------------------------------------------------
# Evaluations and scoring
# ---------------------------------------------------------------------------
class Evaluation(TimestampMixin, Base):
    __tablename__ = "evaluations"
    __table_args__ = (
        UniqueConstraint("submission_id", "judge_id", name="uq_evaluation_submission_judge"),
        Index("ix_evaluations_submission_status", "submission_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    submission_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("submissions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    judge_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("judges.id", ondelete="CASCADE"), nullable=False, index=True
    )
    criteria_scores: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    total_score: Mapped[Decimal] = mapped_column(Numeric(8, 2), nullable=False, default=Decimal("0"))
    comments: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[EvaluationStatus] = mapped_column(
        enum_column(EvaluationStatus, 20), nullable=False, default=EvaluationStatus.DRAFT, server_default=text("'draft'")
    )
    is_suspicious: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    suspicious_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    judge: Mapped[Judge] = relationship(back_populates="evaluations")
    submission: Mapped[Submission] = relationship(back_populates="evaluations", foreign_keys=[submission_id])


class ChallengeScore(TimestampMixin, Base):
    __tablename__ = "challenge_scores"
    __table_args__ = (UniqueConstraint("participant_id", "challenge_id", name="uq_challenge_score_participant_challenge"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    participant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("participants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    challenge_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("challenges.id", ondelete="CASCADE"), nullable=False, index=True
    )
    submission_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("submissions.id", ondelete="CASCADE"), nullable=False
    )
    evaluation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("evaluations.id", ondelete="CASCADE"), nullable=False
    )
    score: Mapped[Decimal] = mapped_column(Numeric(8, 2), nullable=False)
    max_marks: Mapped[int] = mapped_column(Integer, nullable=False)
    evidence_score: Mapped[Decimal] = mapped_column(Numeric(8, 2), nullable=False, default=Decimal("0"))
    geo_accuracy_score: Mapped[Decimal] = mapped_column(Numeric(8, 2), nullable=False, default=Decimal("0"))
    percentage: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False, default=Decimal("0"))

    participant: Mapped[Participant] = relationship(back_populates="challenge_scores")
    challenge: Mapped[Challenge] = relationship(back_populates="challenge_scores")


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_logs_entity", "entity_type", "entity_id"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    actor_role: Mapped[str | None] = mapped_column(String(20), nullable=True)
    action: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    entity_type: Mapped[str] = mapped_column(String(50), nullable=False)
    entity_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    details: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow, index=True)
