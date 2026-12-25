"""Multiple attempts, validation, deadlines, isolation and result visibility tests."""
from __future__ import annotations

import uuid
from datetime import timedelta

from app.database.base import utcnow
from app.database.session import SessionLocal
from app.models import CompetitionSettings
from tests.conftest import (
    API,
    configure_and_start,
    create_challenge,
    create_evaluation,
    create_judge,
    create_participant,
    finalize_evaluation,
    full_scores,
    make_submission,
    submit_attempt,
)


def test_multiple_attempts_are_stored_separately_and_never_overwritten(client, admin_headers):
    participant = create_participant(client, admin_headers)
    challenge = create_challenge(client, admin_headers, hints=["Look at the harbour."])
    configure_and_start(client, admin_headers)

    first_payload = make_submission(
        challenge,
        answers=[{"question_id": challenge["questions"][0]["id"], "answer_text": "First attempt landmark"},
                 {"question_id": challenge["questions"][1]["id"], "answer_text": "First attempt city"}],
        latitude=19.0,
        longitude=72.0,
        methodology="First methodology: compared skyline, checked shadows and matched street furniture.",
    )
    first = client.post(f"{API}/participant/submissions", headers=participant["headers"], json=first_payload)
    assert first.status_code == 201, first.text
    first_data = first.json()
    assert first_data["attempt_number"] == 1
    assert first_data["status"] == "submitted"
    assert first_data["score_released"] is False
    assert first_data["final_score"] is None
    assert len(first_data["answers"]) == 2
    assert len(first_data["evidence"]) == 2
    assert first_data["latitude"] == 19.0 and first_data["longitude"] == 72.0

    second = submit_attempt(
        client,
        participant,
        challenge,
        answers=[{"question_id": challenge["questions"][0]["id"], "answer_text": "Second attempt landmark"},
                 {"question_id": challenge["questions"][1]["id"], "answer_text": "Second attempt city"}],
        latitude=19.075984,
        longitude=72.877656,
        methodology="Second methodology: used reverse image search and confirmed with two mapping services.",
    )
    assert second["attempt_number"] == 2
    assert second["id"] != first_data["id"]

    listing = client.get(f"{API}/participant/submissions", headers=participant["headers"]).json()
    assert listing["total"] == 2
    assert [item["attempt_number"] for item in listing["items"]] == [2, 1]
    assert listing["items"][0]["id"] == second["id"]
    assert listing["items"][1]["id"] == first_data["id"]

    # The first attempt is unchanged after the second was submitted.
    stored_first = client.get(f"{API}/participant/submissions/{first_data['id']}", headers=participant["headers"])
    assert stored_first.status_code == 200
    stored = stored_first.json()
    assert stored["attempt_number"] == 1
    assert stored["answers"][0]["answer_text"] == "First attempt landmark"
    assert stored["latitude"] == 19.0
    assert stored["evidence"][0]["source_url"] == first_payload["evidence"][0]["source_url"]
    assert "First methodology" in stored["methodology"]

    # Submitted attempts cannot be modified or deleted by participants.
    for method in ("PATCH", "PUT", "DELETE"):
        response = client.request(
            method,
            f"{API}/participant/submissions/{first_data['id']}",
            headers=participant["headers"],
            json={"methodology": "Tampered methodology text"},
        )
        assert response.status_code == 405


def test_invalid_submissions_are_rejected(client, admin_headers):
    participant = create_participant(client, admin_headers)
    challenge = create_challenge(client, admin_headers)
    configure_and_start(client, admin_headers)
    url = f"{API}/participant/submissions"

    valid = make_submission(challenge)

    def send(payload):
        return client.post(url, headers=participant["headers"], json=payload)

    bad_url = dict(valid, evidence=[{"source_url": "javascript:alert(1)", "source_description": "Bad source"}])
    assert send(bad_url).status_code == 422

    ftp_url = dict(valid, evidence=[{"source_url": "ftp://example.com/file", "source_description": "FTP source"}])
    assert send(ftp_url).status_code == 422

    no_evidence = dict(valid, evidence=[])
    assert send(no_evidence).status_code == 422

    missing_answer = dict(valid, answers=[valid["answers"][0]])
    response = send(missing_answer)
    assert response.status_code == 422
    assert "required" in response.json()["detail"].lower()

    unknown_question = dict(
        valid,
        answers=[{"question_id": str(uuid.uuid4()), "answer_text": "Unknown question answer"}],
    )
    assert send(unknown_question).status_code == 422

    blank_answer = dict(valid, answers=[dict(valid["answers"][0], answer_text="   ")])
    assert send(blank_answer).status_code == 422

    only_latitude = dict(valid, latitude=19.0, longitude=None)
    assert send(only_latitude).status_code == 422

    bad_latitude = dict(valid, latitude=91.0, longitude=72.0)
    assert send(bad_latitude).status_code == 422

    bad_longitude = dict(valid, latitude=19.0, longitude=181.0)
    assert send(bad_longitude).status_code == 422

    short_methodology = dict(valid, methodology="Too short")
    assert send(short_methodology).status_code == 422

    bad_evidence_question = dict(
        valid,
        evidence=[{"source_url": "https://example.com/source", "source_description": "Source", "question_id": str(uuid.uuid4())}],
    )
    assert send(bad_evidence_question).status_code == 422

    bad_challenge = dict(valid, challenge_id=str(uuid.uuid4()))
    assert send(bad_challenge).status_code == 404

    assert client.get(f"{API}/participant/submissions", headers=participant["headers"]).json()["total"] == 0
    accepted = send(valid)
    assert accepted.status_code == 201
    assert accepted.json()["attempt_number"] == 1


def test_submission_window_challenge_availability_and_deadline(client, admin_headers):
    participant = create_participant(client, admin_headers)
    draft = create_challenge(client, admin_headers, title="Hidden Draft Challenge", publish=False)
    published = create_challenge(client, admin_headers, title="Published Challenge")

    # Before the competition starts, no challenge is accessible and submissions are rejected.
    before = submit_attempt(client, participant, published, expect=409)
    assert "not started" in before["detail"].lower()
    assert client.get(f"{API}/participant/challenges/{published['id']}", headers=participant["headers"]).status_code == 404
    listing = client.get(f"{API}/participant/challenges", headers=participant["headers"]).json()
    assert listing == {"items": [], "total": 0, "competition_status": "draft", "is_open": False}

    configure_and_start(client, admin_headers)
    assert client.get(f"{API}/participant/challenges/{draft['id']}", headers=participant["headers"]).status_code == 404
    assert submit_attempt(client, participant, draft, expect=404)["detail"]

    first = submit_attempt(client, participant, published)
    assert first["attempt_number"] == 1

    paused = client.post(f"{API}/admin/competition/pause", headers=admin_headers)
    assert paused.status_code == 200
    paused_submit = submit_attempt(client, participant, published, expect=409)
    assert "paused" in paused_submit["detail"].lower()
    assert client.get(f"{API}/participant/challenges/{published['id']}", headers=participant["headers"]).status_code == 200
    resumed = client.post(f"{API}/admin/competition/resume", headers=admin_headers)
    assert resumed.status_code == 200
    second = submit_attempt(client, participant, published)
    assert second["attempt_number"] == 2

    # Simulate the server clock passing the deadline.
    with SessionLocal() as db:
        comp = db.get(CompetitionSettings, 1)
        comp.ends_at = utcnow() - timedelta(seconds=1)
        db.commit()
    late = submit_attempt(client, participant, published, expect=409)
    assert "ended" in late["detail"].lower()
    assert client.get(f"{API}/competition/status").json()["status"] == "completed"

    # An unpublished challenge stays hidden after completion too.
    assert client.get(f"{API}/participant/challenges/{draft['id']}", headers=participant["headers"]).status_code == 404


def test_participants_only_see_their_own_submissions(client, admin_headers):
    first = create_participant(client, admin_headers, name="First Participant", username="firstp")
    second = create_participant(client, admin_headers, name="Second Participant", username="secondp")
    challenge = create_challenge(client, admin_headers)
    configure_and_start(client, admin_headers)

    submission = submit_attempt(client, first, challenge)
    assert client.get(f"{API}/participant/submissions/{submission['id']}", headers=second["headers"]).status_code == 404
    assert client.get(f"{API}/participant/submissions", headers=second["headers"]).json()["total"] == 0
    assert client.get(f"{API}/participant/submissions/{submission['id']}", headers=first["headers"]).status_code == 200

    # Another participant cannot reach admin or judge data.
    assert client.get(f"{API}/admin/submissions", headers=second["headers"]).status_code == 403
    assert client.get(f"{API}/admin/submissions/{submission['id']}", headers=second["headers"]).status_code == 403
    assert client.get(f"{API}/judge/submissions/{submission['id']}", headers=second["headers"]).status_code == 403
    assert client.get(f"{API}/admin/leaderboard", headers=second["headers"]).status_code == 403


def test_result_visibility_and_released_score_details(client, admin_headers):
    first = create_participant(client, admin_headers, name="Result Owner", username="resultowner")
    second = create_participant(client, admin_headers, name="Other Participant", username="otherp")
    judge = create_judge(client, admin_headers)
    challenge = create_challenge(client, admin_headers)
    configure_and_start(client, admin_headers)

    first_submission = submit_attempt(client, first, challenge)
    submit_attempt(client, second, challenge)

    evaluation = create_evaluation(
        client,
        judge,
        challenge,
        first_submission["id"],
        overrides={"correct_identification": 20, "evidence_verification": 15, "geographical_accuracy": 20},
        comments="Good evidence, identification needs work.",
    ).json()
    assert evaluation["total_score"] == 85.0
    finalize_evaluation(client, admin_headers, first_submission["id"], evaluation["id"])

    # Results are hidden until the administrator releases them.
    hidden = client.get(f"{API}/participant/results", headers=first["headers"]).json()
    assert hidden["visible"] is False
    assert hidden["total_score"] is None
    assert hidden["challenges"] == []
    hidden_list = client.get(f"{API}/participant/submissions", headers=first["headers"]).json()
    hidden_item = next(item for item in hidden_list["items"] if item["id"] == first_submission["id"])
    assert hidden_item["status"] == "evaluated"
    assert hidden_item["score_released"] is False
    assert hidden_item["final_score"] is None
    assert hidden_item["judge_comments"] is None
    assert hidden_item["criteria_scores"] is None
    hidden_dashboard = client.get(f"{API}/participant/dashboard", headers=first["headers"]).json()
    assert hidden_dashboard["results_visible"] is False
    assert hidden_dashboard["total_score"] is None

    released = client.patch(f"{API}/admin/settings", headers=admin_headers, json={"results_visible": True})
    assert released.status_code == 200
    assert released.json()["results_visible"] is True

    results = client.get(f"{API}/participant/results", headers=first["headers"]).json()
    assert results["visible"] is True
    assert results["participant_code"] == first["code"]
    assert results["total_score"] == 85.0
    assert results["max_available"] == 100.0
    assert results["percentage"] == 85.0
    assert len(results["challenges"]) == 1
    row = results["challenges"][0]
    assert row["best_score"] == 85.0
    assert row["selected_attempt"] == 1
    assert row["evidence_score"] == 15.0
    assert row["geo_accuracy_score"] == 20.0
    assert "rank" not in results

    visible_list = client.get(f"{API}/participant/submissions", headers=first["headers"]).json()
    visible_item = next(item for item in visible_list["items"] if item["id"] == first_submission["id"])
    assert visible_item["score_released"] is True
    assert visible_item["final_score"] == 85.0
    assert visible_item["judge_comments"] == "Good evidence, identification needs work."
    assert visible_item["criteria_scores"]["evidence_verification"] == 15.0

    # The second participant only sees their own (not yet evaluated) record.
    other_results = client.get(f"{API}/participant/results", headers=second["headers"]).json()
    assert other_results["visible"] is True
    assert other_results["total_score"] == 0.0
    assert other_results["challenges"][0]["best_score"] is None
    other_list = client.get(f"{API}/participant/submissions", headers=second["headers"]).json()
    assert other_list["total"] == 1
    assert other_list["items"][0]["score_released"] is False
    assert all(item["id"] != first_submission["id"] for item in other_list["items"])

    dashboard = client.get(f"{API}/participant/dashboard", headers=first["headers"]).json()
    assert dashboard["total_score"] == 85.0
    assert dashboard["max_available"] == 100.0
    assert dashboard["percentage"] == 85.0
    assert dashboard["stats"]["challenges_attempted"] == 1
