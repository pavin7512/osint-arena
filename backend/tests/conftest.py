"""Shared pytest fixtures and helpers for backend API tests.

Tests use a throwaway SQLite database and local private image storage. The production
configuration uses Supabase PostgreSQL and Supabase Storage through the same interfaces.
"""
from __future__ import annotations

import io
import json
import os
import shutil
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

TEST_DIR = Path(__file__).resolve().parent
DB_FILE = TEST_DIR / "test_poa.db"
STORAGE_DIR = TEST_DIR / "_test_storage"

os.environ.update(
    {
        "ENVIRONMENT": "test",
        "DATABASE_URL": f"sqlite:///{DB_FILE.as_posix()}",
        "SECRET_KEY": "test-secret-key-that-is-long-enough-for-tests-0123456789",
        "PUBLIC_BASE_URL": "http://testserver",
        "STORAGE_BACKEND": "local",
        "LOCAL_STORAGE_DIR": str(STORAGE_DIR),
        "SUPABASE_URL": "",
        "SUPABASE_SERVICE_ROLE_KEY": "",
        "CORS_ORIGINS": "http://testserver",
        "LOGIN_MAX_ATTEMPTS": "5",
        "LOGIN_WINDOW_SECONDS": "300",
        "BOOTSTRAP_ADMIN_EMAIL": "",
        "BOOTSTRAP_ADMIN_USERNAME": "",
        "BOOTSTRAP_ADMIN_PASSWORD": "",
    }
)

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.core.rate_limit import login_rate_limiter
from app.database.base import Base
from app.database.session import SessionLocal, engine
from app.main import app
from app.models import CompetitionSettings, CompetitionStatus
from app.services.auth_service import create_admin_account

ADMIN_EMAIL = "arenaadmin@poa-arena.org"
ADMIN_USERNAME = "arenaadmin"
ADMIN_PASSWORD = "Admin#Password2026"
ADMIN_NAME = "Arena Administrator"

INITIAL_PASSWORD = "Initial#Pass2026"
NEW_PASSWORD = "Updated#Pass2026"

API = "/api/v1"


def _make_image(fmt: str = "PNG") -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (12, 12), (20, 110, 90)).save(buffer, format=fmt)
    return buffer.getvalue()


PNG_BYTES = _make_image("PNG")
JPEG_BYTES = _make_image("JPEG")
WEBP_BYTES = _make_image("WEBP")


@pytest.fixture(autouse=True)
def reset_state():
    engine.dispose()
    DB_FILE.unlink(missing_ok=True)
    shutil.rmtree(STORAGE_DIR, ignore_errors=True)
    login_rate_limiter.clear()
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        db.add(
            CompetitionSettings(
                id=1,
                name="PHOTO OSINT ARENA — Test Competition",
                description="Test competition description.",
                duration_minutes=120,
                max_participants=200,
                instructions="Investigate each photograph using public sources.",
                rules="No private data. Submit evidence.",
                status=CompetitionStatus.DRAFT,
                participant_id_year=2026,
                results_visible=False,
            )
        )
        db.commit()
    yield
    engine.dispose()
    DB_FILE.unlink(missing_ok=True)
    shutil.rmtree(STORAGE_DIR, ignore_errors=True)


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def admin_headers(client):
    with SessionLocal() as db:
        create_admin_account(
            db,
            email=ADMIN_EMAIL,
            username=ADMIN_USERNAME,
            full_name=ADMIN_NAME,
            password=ADMIN_PASSWORD,
            must_change_password=False,
        )
    response = client.post(f"{API}/auth/login", json={"identifier": ADMIN_USERNAME, "password": ADMIN_PASSWORD})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def create_participant(
    client: TestClient,
    admin_headers: dict,
    *,
    name: str = "Alice Analyst",
    username: str | None = None,
    email: str | None = None,
    college: str = "Alpha Institute of Technology",
    password: str = INITIAL_PASSWORD,
    new_password: str = NEW_PASSWORD,
    change_password: bool = True,
) -> dict:
    username = username or f"p{uuid.uuid4().hex[:8]}"
    email = email or f"{username}@students.poa-arena.org"
    response = client.post(
        f"{API}/admin/participants",
        headers=admin_headers,
        json={
            "full_name": name,
            "email": email,
            "username": username,
            "college": college,
            "department": "Computer Science",
            "year_of_study": 3,
            "password": password,
        },
    )
    assert response.status_code == 201, response.text
    participant = response.json()["participant"]
    login = client.post(f"{API}/auth/login", json={"identifier": username, "password": password})
    assert login.status_code == 200, login.text
    assert login.json()["user"]["must_change_password"] is True
    headers = bearer(login.json()["access_token"])
    if change_password:
        changed = client.post(
            f"{API}/auth/change-password",
            headers=headers,
            json={"current_password": password, "new_password": new_password},
        )
        assert changed.status_code == 200, changed.text
        headers = bearer(changed.json()["access_token"])
    return {
        "participant": participant,
        "id": participant["id"],
        "code": participant["participant_code"],
        "username": username,
        "email": email,
        "headers": headers,
        "initial_password": password,
        "password": new_password,
    }


def create_judge(
    client: TestClient,
    admin_headers: dict,
    *,
    name: str = "Jordan Judge",
    username: str | None = None,
    email: str | None = None,
    password: str = INITIAL_PASSWORD,
    new_password: str = NEW_PASSWORD,
) -> dict:
    username = username or f"j{uuid.uuid4().hex[:8]}"
    email = email or f"{username}@judges.poa-arena.org"
    response = client.post(
        f"{API}/admin/judges",
        headers=admin_headers,
        json={
            "full_name": name,
            "email": email,
            "username": username,
            "designation": "OSINT Analyst",
            "organization": "Arena Review Board",
            "password": password,
        },
    )
    assert response.status_code == 201, response.text
    judge = response.json()["judge"]
    login = client.post(f"{API}/auth/login", json={"identifier": username, "password": password})
    assert login.status_code == 200, login.text
    headers = bearer(login.json()["access_token"])
    changed = client.post(
        f"{API}/auth/change-password",
        headers=headers,
        json={"current_password": password, "new_password": new_password},
    )
    assert changed.status_code == 200, changed.text
    return {
        "judge": judge,
        "id": judge["id"],
        "username": username,
        "email": email,
        "headers": bearer(changed.json()["access_token"]),
    }


def default_questions() -> list[dict]:
    return [
        {
            "prompt": "Which landmark is shown in the photograph?",
            "question_type": "text",
            "required": True,
            "official_answer": "SECRET_LANDMARK_NAME",
        },
        {
            "prompt": "In which city and country is it located?",
            "question_type": "text",
            "required": True,
            "official_answer": "SECRET_CITY_COUNTRY",
        },
    ]


def create_challenge(
    client: TestClient,
    admin_headers: dict,
    *,
    title: str = "Harbour Clock Tower",
    description: str = "Identify this landmark and its exact location from the photograph.",
    difficulty: str = "medium",
    category: str = "landmark_identification",
    max_marks: int = 100,
    questions: list[dict] | None = None,
    hints: list[str] | None = None,
    answer_key: str = "OFFICIAL ANSWER KEY: Harbour Clock Tower, Mumbai, India.",
    evaluation_criteria: list[dict] | None = None,
    publish: bool = True,
    image_bytes: bytes | None = None,
    image_name: str = "challenge.png",
    image_mime: str = "image/png",
    sanitize_image: bool = False,
    expect: int = 201,
) -> dict:
    data = {
        "title": title,
        "description": description,
        "difficulty": difficulty,
        "category": category,
        "max_marks": str(max_marks),
        "hints": json.dumps(hints or []),
        "questions": json.dumps(questions if questions is not None else default_questions()),
        "official_answer_key": answer_key,
        "evaluation_criteria": json.dumps(evaluation_criteria) if evaluation_criteria is not None else "",
        "sanitize_image": "true" if sanitize_image else "false",
    }
    files = {"image": (image_name, image_bytes if image_bytes is not None else PNG_BYTES, image_mime)}
    response = client.post(f"{API}/admin/challenges", headers=admin_headers, data=data, files=files)
    assert response.status_code == expect, response.text
    challenge = response.json()
    if publish and expect == 201:
        published = client.post(f"{API}/admin/challenges/{challenge['id']}/publish", headers=admin_headers)
        assert published.status_code == 200, published.text
        challenge = published.json()
    return challenge


def configure_and_start(
    client: TestClient,
    admin_headers: dict,
    *,
    duration_minutes: int = 120,
    results_visible: bool | None = None,
    **extra,
) -> dict:
    payload = {"duration_minutes": duration_minutes, **extra}
    if results_visible is not None:
        payload["results_visible"] = results_visible
    updated = client.patch(f"{API}/admin/competition/settings", headers=admin_headers, json=payload)
    assert updated.status_code == 200, updated.text
    started = client.post(f"{API}/admin/competition/start", headers=admin_headers)
    assert started.status_code == 200, started.text
    return started.json()["competition"]


def make_submission(
    challenge: dict,
    *,
    answers: list[dict] | None = None,
    latitude: float | None = 19.075984,
    longitude: float | None = 72.877656,
    evidence: list[dict] | None = None,
    methodology: str = "Used distinctive tower architecture, compared with OpenStreetMap and verified the clock face via a public municipal heritage page.",
) -> dict:
    if answers is None:
        answers = [
            {"question_id": question["id"], "answer_text": "Harbour Clock Tower, Mumbai, India"}
            for question in challenge["questions"]
        ]
    if evidence is None:
        evidence = [
            {
                "source_url": "https://www.openstreetmap.org/node/123456789",
                "source_description": "OpenStreetMap record for the clock tower",
                "question_id": challenge["questions"][0]["id"] if challenge["questions"] else None,
                "notes": "Footprint and roof-line match the reference photograph.",
            },
            {
                "source_url": "https://maps.google.com/?q=19.075984,72.877656",
                "source_description": "Google Maps street view cross-check",
                "notes": "Clock face and surrounding buildings match.",
            },
        ]
    return {
        "challenge_id": challenge["id"],
        "answers": answers,
        "latitude": latitude,
        "longitude": longitude,
        "evidence": evidence,
        "methodology": methodology,
    }


def submit_attempt(client: TestClient, participant: dict, challenge: dict, *, expect: int = 201, **overrides) -> dict:
    response = client.post(
        f"{API}/participant/submissions",
        headers=participant["headers"],
        json=make_submission(challenge, **overrides),
    )
    assert response.status_code == expect, response.text
    return response.json()


def full_scores(challenge: dict, overrides: dict[str, float] | None = None) -> dict[str, float]:
    scores = {criterion["key"]: float(criterion["max_marks"]) for criterion in challenge["evaluation_criteria"]}
    if overrides:
        scores.update(overrides)
    return scores


def create_evaluation(
    client: TestClient,
    judge: dict,
    challenge: dict,
    submission_id: str,
    *,
    scores: dict[str, float] | None = None,
    overrides: dict[str, float] | None = None,
    complete: bool = True,
    comments: str = "Accurate identification with verifiable public evidence.",
    is_suspicious: bool = False,
    suspicious_reason: str | None = None,
    expect: int = 201,
):
    payload = {
        "submission_id": submission_id,
        "criteria_scores": scores if scores is not None else full_scores(challenge, overrides),
        "comments": comments,
        "complete": complete,
        "is_suspicious": is_suspicious,
    }
    if suspicious_reason is not None:
        payload["suspicious_reason"] = suspicious_reason
    response = client.post(f"{API}/judge/evaluations", headers=judge["headers"], json=payload)
    assert response.status_code == expect, response.text
    return response


def finalize_evaluation(client: TestClient, admin_headers: dict, submission_id: str, evaluation_id: str, *, expect: int = 200):
    response = client.post(
        f"{API}/admin/submissions/{submission_id}/finalize",
        headers=admin_headers,
        json={"evaluation_id": evaluation_id},
    )
    assert response.status_code == expect, response.text
    return response


def evaluate_and_finalize(
    client: TestClient,
    admin_headers: dict,
    judge: dict,
    challenge: dict,
    submission: dict,
    *,
    scores: dict[str, float] | None = None,
    overrides: dict[str, float] | None = None,
    complete: bool = True,
    comments: str = "Accurate identification with verifiable public evidence.",
) -> tuple[dict, dict]:
    evaluation = create_evaluation(
        client, judge, challenge, submission["id"], scores=scores, overrides=overrides, complete=complete, comments=comments
    ).json()
    if complete:
        finalize_evaluation(client, admin_headers, submission["id"], evaluation["id"])
    return evaluation, evaluation


def leaderboard(client: TestClient, admin_headers: dict, **params) -> dict:
    response = client.get(f"{API}/admin/leaderboard", headers=admin_headers, params=params)
    assert response.status_code == 200, response.text
    return response.json()
