"""Challenge management, private image storage and participant-safe responses."""
from __future__ import annotations

import copy
import io
import json
from urllib.parse import urlsplit

from PIL import Image

from tests.conftest import (
    API,
    JPEG_BYTES,
    PNG_BYTES,
    WEBP_BYTES,
    configure_and_start,
    create_challenge,
    create_judge,
    create_participant,
    default_questions,
)
from app.schemas.challenge import default_rubric


def _fetch_image(client, url: str):
    parts = urlsplit(url)
    assert parts.path.startswith("/api/v1/challenges/")
    return client.get(f"{parts.path}?{parts.query}")


def test_upload_private_image_publish_and_no_answer_leak(client, admin_headers):
    challenge = create_challenge(client, admin_headers, publish=False)
    assert challenge["status"] == "draft"
    assert challenge["image_sanitized"] is False
    assert challenge["published_at"] is None
    assert any(q["official_answer"] == "SECRET_LANDMARK_NAME" for q in challenge["questions"])
    assert "OFFICIAL ANSWER KEY" in challenge["official_answer_key"]
    assert len(challenge["evaluation_criteria"]) == 6
    assert sum(item["max_marks"] for item in challenge["evaluation_criteria"]) == 100

    image = _fetch_image(client, challenge["image_url"])
    assert image.status_code == 200
    assert image.headers["content-type"].startswith("image/png")
    assert image.content == PNG_BYTES

    # Tampered or missing signatures are rejected.
    parts = urlsplit(challenge["image_url"])
    tampered = client.get(f"{parts.path}?{parts.query[:-1]}{'0' if parts.query[-1] != '0' else '1'}")
    assert tampered.status_code == 403
    assert client.get(parts.path).status_code == 422

    participant = create_participant(client, admin_headers)
    configure_and_start(client, admin_headers)

    # Draft challenges are invisible to participants.
    assert client.get(f"{API}/participant/challenges/{challenge['id']}", headers=participant["headers"]).status_code == 404
    assert client.get(f"{API}/participant/challenges", headers=participant["headers"]).json()["total"] == 0

    published = client.post(f"{API}/admin/challenges/{challenge['id']}/publish", headers=admin_headers)
    assert published.status_code == 200
    published_challenge = published.json()
    assert published_challenge["status"] == "published"
    assert published_challenge["published_at"] is not None

    listing = client.get(f"{API}/participant/challenges", headers=participant["headers"]).json()
    assert listing["total"] == 1
    assert listing["items"][0]["title"] == challenge["title"]
    assert listing["items"][0]["best_score"] is None
    assert listing["items"][0]["image_url"]

    detail_response = client.get(f"{API}/participant/challenges/{challenge['id']}", headers=participant["headers"])
    assert detail_response.status_code == 200
    detail = detail_response.json()
    assert detail["can_submit"] is True
    assert len(detail["questions"]) == 2
    assert all("official_answer" not in question for question in detail["questions"])
    raw_text = detail_response.text
    assert "SECRET_LANDMARK_NAME" not in raw_text
    assert "SECRET_CITY_COUNTRY" not in raw_text
    assert "OFFICIAL ANSWER KEY" not in raw_text
    assert "official_answer_key" not in raw_text
    assert "evaluation_criteria" not in raw_text
    assert "image_url" in detail and detail["image_url"]
    assert _fetch_image(client, detail["image_url"]).content == PNG_BYTES


def test_unpublish_archive_and_rubric_updates(client, admin_headers):
    participant = create_participant(client, admin_headers)
    configure_and_start(client, admin_headers)
    challenge = create_challenge(client, admin_headers, title="Unpublished Protection Check")
    assert client.get(f"{API}/participant/challenges/{challenge['id']}", headers=participant["headers"]).status_code == 200

    unpublished = client.post(f"{API}/admin/challenges/{challenge['id']}/unpublish", headers=admin_headers)
    assert unpublished.status_code == 200
    assert unpublished.json()["status"] == "unpublished"
    assert client.get(f"{API}/participant/challenges/{challenge['id']}", headers=participant["headers"]).status_code == 404
    assert client.get(f"{API}/participant/challenges", headers=participant["headers"]).json()["total"] == 0
    # Unpublishing an unpublished challenge is a conflict.
    assert client.post(f"{API}/admin/challenges/{challenge['id']}/unpublish", headers=admin_headers).status_code == 409

    republished = client.post(f"{API}/admin/challenges/{challenge['id']}/publish", headers=admin_headers)
    assert republished.status_code == 200
    assert client.get(f"{API}/participant/challenges/{challenge['id']}", headers=participant["headers"]).status_code == 200

    # Edit questions and adjust the rubric together with maximum marks.
    questions = [
        {"id": q["id"], "prompt": q["prompt"], "question_type": q["question_type"], "required": q["required"], "official_answer": q["official_answer"]}
        for q in challenge["questions"]
    ]
    questions[0]["prompt"] = "Which landmark is shown in this photograph? Give its common name."
    questions.append({"prompt": "What colour is the clock face?", "question_type": "text", "required": False, "official_answer": "White"})
    rubric = copy.deepcopy(default_rubric())
    rubric[0]["max_marks"] = 30
    rubric[1]["max_marks"] = 30
    rubric[2]["max_marks"] = 20
    rubric[3]["max_marks"] = 20
    rubric[4]["max_marks"] = 15
    rubric[5]["max_marks"] = 15
    assert sum(item["max_marks"] for item in rubric) == 130

    mismatched = client.patch(
        f"{API}/admin/challenges/{challenge['id']}",
        headers=admin_headers,
        data={"max_marks": "130"},
    )
    assert mismatched.status_code == 422
    assert "rubric" in mismatched.json()["detail"].lower()

    edited = client.patch(
        f"{API}/admin/challenges/{challenge['id']}",
        headers=admin_headers,
        data={
            "title": "Harbour Clock Tower — Revised",
            "max_marks": "130",
            "evaluation_criteria": json.dumps(rubric),
            "questions": json.dumps(questions),
            "hints": json.dumps(["Look at the clock face.", "Check the harbour skyline."]),
        },
    )
    assert edited.status_code == 200, edited.text
    edited_data = edited.json()
    assert edited_data["title"] == "Harbour Clock Tower — Revised"
    assert edited_data["max_marks"] == 130
    assert len(edited_data["questions"]) == 3
    assert edited_data["questions"][0]["prompt"].startswith("Which landmark is shown in this photograph?")
    assert len(edited_data["hints"]) == 2

    # Archive keeps the record and blocks edits.
    archived = client.post(f"{API}/admin/challenges/{challenge['id']}/archive", headers=admin_headers)
    assert archived.status_code == 200
    assert archived.json()["status"] == "archived"
    assert archived.json()["archived_at"] is not None
    assert client.get(f"{API}/participant/challenges/{challenge['id']}", headers=participant["headers"]).status_code == 404
    edit_archived = client.patch(
        f"{API}/admin/challenges/{challenge['id']}", headers=admin_headers, data={"title": "Should not change"}
    )
    assert edit_archived.status_code == 409
    assert client.delete(f"{API}/admin/challenges/{challenge['id']}", headers=admin_headers).status_code == 409


def test_challenge_validation_and_image_types(client, admin_headers):
    bad_rubric = copy.deepcopy(default_rubric())
    bad_rubric[0]["max_marks"] = 30  # total becomes 105
    response = create_challenge(client, admin_headers, evaluation_criteria=bad_rubric, publish=False, expect=422)
    assert "add up" in response["detail"].lower()

    fake = create_challenge(client, admin_headers, image_bytes=b"this is not an image", publish=False, expect=422)
    assert "Unsupported image format" in fake["detail"]

    questions = default_questions()
    questions.append({"prompt": "", "question_type": "text", "required": True})
    invalid_question = create_challenge(client, admin_headers, questions=questions, publish=False, expect=422)
    assert "questions" in invalid_question["detail"].lower()

    # JPEG and WebP uploads are supported and preserve the original bytes by default.
    jpeg = create_challenge(
        client, admin_headers, title="JPEG Challenge", image_bytes=JPEG_BYTES, image_name="scene.jpg", image_mime="image/jpeg", publish=False
    )
    assert jpeg["image_mime"] == "image/jpeg"
    assert _fetch_image(client, jpeg["image_url"]).content == JPEG_BYTES
    webp = create_challenge(
        client, admin_headers, title="WebP Challenge", image_bytes=WEBP_BYTES, image_name="scene.webp", image_mime="image/webp", publish=False
    )
    assert webp["image_mime"] == "image/webp"
    assert _fetch_image(client, webp["image_url"]).content == WEBP_BYTES
    assert len(PNG_BYTES) > 0


def test_metadata_sanitised_copy_is_opt_in(client, admin_headers):
    image = Image.new("RGB", (24, 24), (200, 60, 40))
    exif = image.getexif()
    exif[0x010E] = "Hidden Camera Note 12345"
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", exif=exif)
    raw = buffer.getvalue()
    assert b"Hidden Camera Note 12345" in raw

    original = create_challenge(
        client, admin_headers, title="Original Metadata Kept", image_bytes=raw, image_name="original.jpg", image_mime="image/jpeg", publish=False
    )
    assert original["image_sanitized"] is False
    kept = _fetch_image(client, original["image_url"]).content
    assert kept == raw
    assert b"Hidden Camera Note 12345" in kept

    cleaned = create_challenge(
        client,
        admin_headers,
        title="Sanitised Copy",
        image_bytes=raw,
        image_name="sanitised.jpg",
        image_mime="image/jpeg",
        sanitize_image=True,
        publish=False,
    )
    assert cleaned["image_sanitized"] is True
    cleaned_bytes = _fetch_image(client, cleaned["image_url"]).content
    assert len(cleaned_bytes) > 0
    assert b"Hidden Camera Note 12345" not in cleaned_bytes
    with Image.open(io.BytesIO(cleaned_bytes)) as check:
        assert check.size == (24, 24)


def test_only_admin_can_manage_challenges(client, admin_headers):
    participant = create_participant(client, admin_headers)
    judge = create_judge(client, admin_headers)
    challenge = create_challenge(client, admin_headers, publish=False)

    for headers in (participant["headers"], judge["headers"]):
        listing = client.get(f"{API}/admin/challenges", headers=headers)
        assert listing.status_code == 403
        publish = client.post(f"{API}/admin/challenges/{challenge['id']}/publish", headers=headers)
        assert publish.status_code == 403
        update = client.patch(f"{API}/admin/challenges/{challenge['id']}", headers=headers, data={"title": "Nope"})
        assert update.status_code == 403
        delete = client.delete(f"{API}/admin/challenges/{challenge['id']}", headers=headers)
        assert delete.status_code == 403
    assert client.get(f"{API}/admin/challenges").status_code == 401
