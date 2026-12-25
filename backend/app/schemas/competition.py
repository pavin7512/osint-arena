from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, Field, field_validator, model_validator

from app.models import CompetitionStatus


class CompetitionSettingsUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=3, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    competition_date: date | None = None
    scheduled_start_at: datetime | None = None
    scheduled_end_at: datetime | None = None
    duration_minutes: int | None = Field(default=None, ge=5, le=1440)
    max_participants: int | None = Field(default=None, ge=1, le=100000)
    instructions: str | None = Field(default=None, max_length=10000)
    rules: str | None = Field(default=None, max_length=10000)
    participant_id_year: int | None = Field(default=None, ge=2020, le=2100)
    results_visible: bool | None = None

    @field_validator("name", "description", "instructions", "rules")
    @classmethod
    def _strip_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip()

    @field_validator("name")
    @classmethod
    def _name_not_blank(cls, value: str | None) -> str | None:
        if value is not None and len(value) < 3:
            raise ValueError("Competition name must be at least 3 characters.")
        return value

    @model_validator(mode="after")
    def _scheduled_order(self) -> "CompetitionSettingsUpdate":
        if self.scheduled_start_at and self.scheduled_end_at:
            if self.scheduled_end_at <= self.scheduled_start_at:
                raise ValueError("Scheduled end time must be after the scheduled start time.")
        return self


class CompetitionOut(BaseModel):
    id: int
    name: str
    description: str
    competition_date: date | None
    scheduled_start_at: datetime | None
    scheduled_end_at: datetime | None
    duration_minutes: int
    max_participants: int
    instructions: str
    rules: str
    status: CompetitionStatus
    participant_id_year: int
    results_visible: bool
    started_at: datetime | None
    ends_at: datetime | None
    paused_at: datetime | None
    completed_at: datetime | None
    # Server-authoritative timing values
    server_time: datetime
    remaining_seconds: int
    timer_running: bool
    can_submit: bool
    published_challenges_count: int


class CompetitionPublicStatus(BaseModel):
    name: str
    status: CompetitionStatus
    server_time: datetime
    scheduled_start_at: datetime | None
    scheduled_end_at: datetime | None
    started_at: datetime | None
    ends_at: datetime | None
    remaining_seconds: int
    timer_running: bool
    can_submit: bool


class CompetitionActionResponse(BaseModel):
    message: str
    competition: CompetitionOut
