"""Challenge management (admin) and signed image delivery."""
from __future__ import annotations

import logging
import uuid

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, Response, UploadFile, status
from fastapi import Depends
from pydantic import TypeAdapter, ValidationError
from sqlalchemy import func, or_, select
from sqlalchemy.orm import selectinload

from app.core.config import get_settings
from app.core.dependencies import AdminDep, DbDep
from app.database.base import utcnow
from app.models import (
    Answer,
    CATEGORY_LABELS,
    Challenge,
    ChallengeCategory,
    ChallengeStatus,
    Difficulty,
    Question,
    QuestionType,
    Submission,
)
from app.schemas.challenge import (
    ChallengeAdminListResponse,
    ChallengeAdminOut,
    QuestionAdminOut,
    RubricCriterion,
    QuestionInput,
    default_rubric,
    validate_rubric,
)
from app.schemas.common import MessageResponse
from app.services.audit import log_audit
from app.services.scoring_service import recalc_challenge_for_all
from app.services.storage_service import StorageError, storage_service

logger = logging.getLogger("photo_osint_arena.challenges")
settings = get_settings()

admin_router = APIRouter(prefix="/admin/challenges", tags=["Admin · Challenges"])
public_router = APIRouter(prefix="/challenges", tags=["Challenges"])


# ---------------------------------------------------------------------------
# Parsing helpers
# ---------------------------------------------------------------------------
def _validation_message(label: str, exc: ValidationError) -> str:
    errors = exc.errors()
    if not errors:
        return f"Invalid {label}."
    first = errors[0]
    location = ".".join(str(part) for part in first.get("loc", ()))
    message = first.get("msg", "Invalid value")
    return f"{label}: {message}" + (f" ({location})" if location else "")


def _parse_questions(raw: str) -> list[QuestionInput]:
    try:
        items = TypeAdapter(list[QuestionInput]).validate_json(raw or "")
    except ValidationError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=_validation_message("questions", exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Questions must be a valid JSON array.") from exc
    if not items:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Add at least one investigation question.")
    if len(items) > 30:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="A challenge can have at most 30 questions.")
    ids = [item.id for item in items if item.id is not None]
    if len(ids) != len(set(ids)):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Duplicate question IDs in payload.")
    return items


def _parse_hints(raw: str) -> list[str]:
    try:
        hints = TypeAdapter(list[str]).validate_json(raw or "")
    except (ValidationError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Hints must be a JSON array of text strings.") from exc
    cleaned: list[str] = []
    for hint in hints:
        hint = hint.strip()
        if not hint:
            continue
        if len(hint) > 500:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Each hint must be at most 500 characters.")
        cleaned.append(hint)
    if len(cleaned) > 10:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="A challenge can have at most 10 hints.")
    return cleaned


def _parse_rubric(raw: str, max_marks: int) -> list[dict]:
    raw = (raw or "").strip()
    if not raw or raw in ("[]", "null"):
        criteria = default_rubric()
    else:
        try:
            items = TypeAdapter(list[RubricCriterion]).validate_json(raw)
        except ValidationError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=_validation_message("evaluation criteria", exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Evaluation criteria must be a valid JSON array.") from exc
        criteria = [item.model_dump() for item in items]
    try:
        return validate_rubric(criteria, max_marks)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc


def _clean_title(value: str) -> str:
    value = value.strip()
    if len(value) < 3 or len(value) > 200:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Challenge title must be between 3 and 200 characters.")
    return value


def _clean_description(value: str) -> str:
    value = value.strip()
    if len(value) < 10 or len(value) > 10000:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Challenge description must be between 10 and 10000 characters.")
    return value


def _read_upload(upload: UploadFile) -> bytes:
    data = upload.file.read(settings.max_image_bytes + 1)
    if len(data) > settings.max_image_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Image is too large. Maximum size is {settings.max_image_bytes // (1024 * 1024)} MB.",
        )
    return data


def _upload_image(challenge_id: uuid.UUID, upload: UploadFile, sanitise: bool) -> dict:
    data = _read_upload(upload)
    try:
        return storage_service.upload_image(challenge_id, data, upload.filename, sanitise=sanitise)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    except StorageError as exc:
        logger.error("Storage upload error: %s", exc)
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc


def _safe_image_url(challenge: Challenge) -> str | None:
    try:
        return storage_service.create_signed_image_url(challenge.id, challenge.image_path)
    except StorageError as exc:
        logger.error("Could not sign image URL for challenge %s: %s", challenge.id, exc)
        return None


def _admin_out(challenge: Challenge, submission_count: int = 0) -> ChallengeAdminOut:
    return ChallengeAdminOut(
        id=challenge.id,
        title=challenge.title,
        description=challenge.description,
        difficulty=challenge.difficulty,
        category=challenge.category,
        category_label=CATEGORY_LABELS.get(challenge.category.value, challenge.category.value),
        max_marks=challenge.max_marks,
        status=challenge.status,
        hints=list(challenge.hints or []),
        image_url=_safe_image_url(challenge),
        image_filename=challenge.image_filename,
        image_mime=challenge.image_mime,
        image_size=challenge.image_size,
        image_sanitized=challenge.image_sanitized,
        official_answer_key=challenge.official_answer_key,
        evaluation_criteria=list(challenge.evaluation_criteria or []),
        created_at=challenge.created_at,
        updated_at=challenge.updated_at,
        published_at=challenge.published_at,
        archived_at=challenge.archived_at,
        questions=[
            QuestionAdminOut(
                id=q.id,
                prompt=q.prompt,
                question_type=q.question_type,
                required=q.required,
                order_index=q.order_index,
                official_answer=q.official_answer,
            )
            for q in sorted(challenge.questions, key=lambda item: item.order_index)
        ],
        submission_count=submission_count,
    )


# ---------------------------------------------------------------------------
# Admin endpoints
# ---------------------------------------------------------------------------
@admin_router.get("", response_model=ChallengeAdminListResponse)
def list_challenges(
    admin: AdminDep,
    db: DbDep,
    search: str | None = Query(default=None, max_length=120),
    status_filter: ChallengeStatus | None = Query(default=None, alias="status"),
    difficulty: Difficulty | None = Query(default=None),
    category: ChallengeCategory | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
) -> ChallengeAdminListResponse:
    query = select(Challenge).options(selectinload(Challenge.questions))
    count_query = select(func.count()).select_from(Challenge)
    filters = []
    if search and search.strip():
        term = f"%{search.strip()}%"
        filters.append(or_(Challenge.title.ilike(term), Challenge.description.ilike(term)))
    if status_filter is not None:
        filters.append(Challenge.status == status_filter)
    if difficulty is not None:
        filters.append(Challenge.difficulty == difficulty)
    if category is not None:
        filters.append(Challenge.category == category)
    if filters:
        query = query.where(*filters)
        count_query = count_query.where(*filters)
    total = int(db.execute(count_query).scalar_one())
    rows = db.execute(
        query.order_by(Challenge.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
    ).scalars().all()
    counts: dict = {}
    if rows:
        counts = dict(
            db.execute(
                select(Submission.challenge_id, func.count(Submission.id))
                .where(Submission.challenge_id.in_([row.id for row in rows]))
                .group_by(Submission.challenge_id)
            ).all()
        )
    return ChallengeAdminListResponse(
        items=[_admin_out(row, int(counts.get(row.id, 0))) for row in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@admin_router.post("", response_model=ChallengeAdminOut, status_code=status.HTTP_201_CREATED)
def create_challenge(
    request: Request,
    admin: AdminDep,
    db: DbDep,
    title: str = Form(...),
    description: str = Form(...),
    difficulty: Difficulty = Form(...),
    category: ChallengeCategory = Form(...),
    max_marks: int = Form(default=100, ge=1, le=1000),
    hints: str = Form(default="[]"),
    questions: str = Form(...),
    official_answer_key: str = Form(default=""),
    evaluation_criteria: str = Form(default=""),
    sanitize_image: bool = Form(default=False),
    image: UploadFile = File(...),
) -> ChallengeAdminOut:
    title_value = _clean_title(title)
    description_value = _clean_description(description)
    if len(official_answer_key) > 20000:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Official answer key must be at most 20000 characters.")
    hint_list = _parse_hints(hints)
    question_inputs = _parse_questions(questions)
    rubric = _parse_rubric(evaluation_criteria, max_marks)

    challenge_id = uuid.uuid4()
    stored = _upload_image(challenge_id, image, sanitize_image)
    challenge = Challenge(
        id=challenge_id,
        title=title_value,
        description=description_value,
        difficulty=difficulty,
        category=category,
        max_marks=max_marks,
        status=ChallengeStatus.DRAFT,
        hints=hint_list,
        image_path=stored["path"],
        image_filename=stored["filename"],
        image_mime=stored["mime"],
        image_size=stored["size"],
        image_sanitized=stored["sanitized"],
        official_answer_key=official_answer_key.strip(),
        evaluation_criteria=rubric,
        created_by=admin.id,
    )
    for index, item in enumerate(question_inputs):
        challenge.questions.append(
            Question(
                prompt=item.prompt,
                question_type=item.question_type,
                required=item.required,
                order_index=index,
                official_answer=item.official_answer,
            )
        )
    db.add(challenge)
    try:
        db.flush()
        log_audit(
            db, admin, "CHALLENGE_CREATED", "challenge", challenge.id,
            {"title": challenge.title, "difficulty": difficulty.value, "max_marks": max_marks, "image_sanitized": stored["sanitized"]},
            request,
        )
        db.commit()
    except Exception:
        db.rollback()
        storage_service.delete_image(stored["path"])
        raise
    db.refresh(challenge)
    db.expire(challenge, ["questions"])
    return _admin_out(challenge, 0)


@admin_router.patch("/{challenge_id}", response_model=ChallengeAdminOut)
def update_challenge(
    challenge_id: uuid.UUID,
    request: Request,
    admin: AdminDep,
    db: DbDep,
    title: str | None = Form(default=None),
    description: str | None = Form(default=None),
    difficulty: Difficulty | None = Form(default=None),
    category: ChallengeCategory | None = Form(default=None),
    max_marks: int | None = Form(default=None, ge=1, le=1000),
    hints: str | None = Form(default=None),
    questions: str | None = Form(default=None),
    official_answer_key: str | None = Form(default=None),
    evaluation_criteria: str | None = Form(default=None),
    sanitize_image: bool = Form(default=False),
    image: UploadFile | None = File(default=None),
) -> ChallengeAdminOut:
    challenge = db.execute(
        select(Challenge).options(selectinload(Challenge.questions)).where(Challenge.id == challenge_id)
    ).scalars().first()
    if challenge is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Challenge not found.")
    if challenge.status == ChallengeStatus.ARCHIVED:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Archived challenges cannot be edited.")

    changed: list[str] = []
    new_max_marks = max_marks if max_marks is not None else challenge.max_marks

    if title is not None:
        value = _clean_title(title)
        if value != challenge.title:
            challenge.title = value
            changed.append("title")
    if description is not None:
        value = _clean_description(description)
        if value != challenge.description:
            challenge.description = value
            changed.append("description")
    if difficulty is not None and difficulty != challenge.difficulty:
        challenge.difficulty = difficulty
        changed.append("difficulty")
    if category is not None and category != challenge.category:
        challenge.category = category
        changed.append("category")

    # Rubric and maximum marks must stay consistent.
    new_rubric: list[dict] | None = None
    if evaluation_criteria is not None:
        new_rubric = _parse_rubric(evaluation_criteria, new_max_marks)
    elif new_max_marks != challenge.max_marks:
        if not challenge.evaluation_criteria:
            new_rubric = _parse_rubric("", new_max_marks)
        else:
            try:
                new_rubric = validate_rubric(challenge.evaluation_criteria, new_max_marks)
            except ValueError as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"{exc} Update the evaluation criteria together with the maximum marks.",
                ) from exc
    if new_rubric is not None:
        challenge.evaluation_criteria = new_rubric
        changed.append("evaluation_criteria")
    if new_max_marks != challenge.max_marks:
        challenge.max_marks = new_max_marks
        changed.append("max_marks")

    if hints is not None:
        challenge.hints = _parse_hints(hints)
        changed.append("hints")
    if official_answer_key is not None:
        if len(official_answer_key) > 20000:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Official answer key must be at most 20000 characters.")
        challenge.official_answer_key = official_answer_key.strip()
        changed.append("official_answer_key")

    # Synchronise questions. Answered questions cannot be removed, to preserve audit integrity.
    if questions is not None:
        question_inputs = _parse_questions(questions)
        existing = {q.id: q for q in challenge.questions}
        incoming_ids = {item.id for item in question_inputs if item.id is not None}
        unknown = incoming_ids - set(existing.keys())
        if unknown:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="One or more question IDs do not belong to this challenge.")
        removed = [q for qid, q in existing.items() if qid not in incoming_ids]
        for question in removed:
            answer_count = int(db.execute(select(func.count()).select_from(Answer).where(Answer.question_id == question.id)).scalar_one())
            if answer_count > 0:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="A question that already has participant answers cannot be removed. Edit its text instead.",
                )
        for index, item in enumerate(question_inputs):
            if item.id is not None and item.id in existing:
                question = existing[item.id]
                question.prompt = item.prompt
                question.question_type = item.question_type
                question.required = item.required
                question.order_index = index
                question.official_answer = item.official_answer
            else:
                challenge.questions.append(
                    Question(
                        prompt=item.prompt,
                        question_type=item.question_type,
                        required=item.required,
                        order_index=index,
                        official_answer=item.official_answer,
                    )
                )
        for question in removed:
            challenge.questions.remove(question)
        changed.append("questions")

    # Optional image replacement. The old file is removed only after a successful commit.
    old_image_path: str | None = None
    new_stored: dict | None = None
    if image is not None and image.filename:
        new_stored = _upload_image(challenge.id, image, sanitize_image)
        old_image_path = challenge.image_path
        challenge.image_path = new_stored["path"]
        challenge.image_filename = new_stored["filename"]
        challenge.image_mime = new_stored["mime"]
        challenge.image_size = new_stored["size"]
        challenge.image_sanitized = new_stored["sanitized"]
        changed.append("image")

    challenge.updated_at = utcnow()
    try:
        db.flush()
        log_audit(
            db, admin, "CHALLENGE_UPDATED", "challenge", challenge.id,
            {"title": challenge.title, "fields": sorted(set(changed)), "image_sanitized": challenge.image_sanitized},
            request,
        )
        db.commit()
    except Exception:
        db.rollback()
        if new_stored:
            storage_service.delete_image(new_stored["path"])
        raise
    if old_image_path and new_stored:
        storage_service.delete_image(old_image_path)
    db.refresh(challenge)
    db.expire(challenge, ["questions"])
    count = int(db.execute(select(func.count(Submission.id)).where(Submission.challenge_id == challenge.id)).scalar_one())
    return _admin_out(challenge, count)


def _get_challenge(db, challenge_id: uuid.UUID) -> Challenge:
    challenge = db.execute(
        select(Challenge).options(selectinload(Challenge.questions)).where(Challenge.id == challenge_id)
    ).scalars().first()
    if challenge is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Challenge not found.")
    return challenge


@admin_router.post("/{challenge_id}/publish", response_model=ChallengeAdminOut)
def publish_challenge(challenge_id: uuid.UUID, request: Request, admin: AdminDep, db: DbDep) -> ChallengeAdminOut:
    challenge = _get_challenge(db, challenge_id)
    if challenge.status == ChallengeStatus.PUBLISHED:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This challenge is already published.")
    if challenge.status == ChallengeStatus.ARCHIVED:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Archived challenges cannot be published.")
    if not challenge.questions:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Add at least one question before publishing.")
    try:
        validate_rubric(challenge.evaluation_criteria or [], challenge.max_marks)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    now = utcnow()
    challenge.status = ChallengeStatus.PUBLISHED
    challenge.published_at = now
    challenge.archived_at = None
    challenge.updated_at = now
    db.flush()
    log_audit(db, admin, "CHALLENGE_PUBLISHED", "challenge", challenge.id, {"title": challenge.title}, request)
    # Re-activating a previously unpublished challenge restores valid finalised scores for it.
    recalc_challenge_for_all(db, challenge.id, actor=admin, request=request, reason="CHALLENGE_PUBLISHED")
    db.commit()
    db.refresh(challenge)
    db.expire(challenge, ["questions"])
    return _admin_out(challenge, _submission_count(db, challenge.id))


def _submission_count(db, challenge_id: uuid.UUID) -> int:
    return int(db.execute(select(func.count(Submission.id)).where(Submission.challenge_id == challenge_id)).scalar_one())


@admin_router.post("/{challenge_id}/unpublish", response_model=ChallengeAdminOut)
def unpublish_challenge(challenge_id: uuid.UUID, request: Request, admin: AdminDep, db: DbDep) -> ChallengeAdminOut:
    challenge = _get_challenge(db, challenge_id)
    if challenge.status != ChallengeStatus.PUBLISHED:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Only a published challenge can be unpublished.")
    challenge.status = ChallengeStatus.UNPUBLISHED
    challenge.updated_at = utcnow()
    db.flush()
    log_audit(db, admin, "CHALLENGE_UNPUBLISHED", "challenge", challenge.id, {"title": challenge.title}, request)
    # Unpublished challenges are excluded from scores, so the leaderboard stays consistent.
    recalc_challenge_for_all(db, challenge.id, actor=admin, request=request, reason="CHALLENGE_UNPUBLISHED")
    db.commit()
    db.refresh(challenge)
    db.expire(challenge, ["questions"])
    return _admin_out(challenge, _submission_count(db, challenge.id))


def _archive_challenge(db, challenge: Challenge, admin, request: Request) -> Challenge:
    if challenge.status == ChallengeStatus.ARCHIVED:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This challenge is already archived.")
    challenge.status = ChallengeStatus.ARCHIVED
    challenge.archived_at = utcnow()
    challenge.updated_at = utcnow()
    db.flush()
    log_audit(db, admin, "CHALLENGE_ARCHIVED", "challenge", challenge.id, {"title": challenge.title}, request)
    recalc_challenge_for_all(db, challenge.id, actor=admin, request=request, reason="CHALLENGE_ARCHIVED")
    db.commit()
    db.refresh(challenge)
    db.expire(challenge, ["questions"])
    return challenge


@admin_router.post("/{challenge_id}/archive", response_model=ChallengeAdminOut)
def archive_challenge(challenge_id: uuid.UUID, request: Request, admin: AdminDep, db: DbDep) -> ChallengeAdminOut:
    challenge = _get_challenge(db, challenge_id)
    challenge = _archive_challenge(db, challenge, admin, request)
    return _admin_out(challenge, _submission_count(db, challenge.id))


@admin_router.delete("/{challenge_id}", response_model=MessageResponse)
def delete_challenge(challenge_id: uuid.UUID, request: Request, admin: AdminDep, db: DbDep) -> MessageResponse:
    """Archive a challenge. Submissions and audit history are retained."""
    challenge = _get_challenge(db, challenge_id)
    _archive_challenge(db, challenge, admin, request)
    return MessageResponse(message="Challenge archived. Submissions and audit history are retained.")


# ---------------------------------------------------------------------------
# Short-lived signed image delivery for local storage (Supabase uses its own signed URLs)
# ---------------------------------------------------------------------------
@public_router.get("/{challenge_id}/image", include_in_schema=False)
def local_image(
    challenge_id: uuid.UUID,
    db: DbDep,
    exp: int = Query(...),
    sig: str = Query(..., max_length=128),
) -> Response:
    if storage_service.backend != "local":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Image not found.")
    if not storage_service.verify_local_signature(challenge_id, exp, sig):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This image link is invalid or has expired.")
    challenge = db.get(Challenge, challenge_id)
    if challenge is None or not challenge.image_path:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Image not found.")
    try:
        data = storage_service.read_local_image(challenge.image_path)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Image not found.") from exc
    return Response(
        content=data,
        media_type=challenge.image_mime,
        headers={
            "Cache-Control": "private, max-age=300",
            "Content-Disposition": "inline",
            "X-Content-Type-Options": "nosniff",
        },
    )
