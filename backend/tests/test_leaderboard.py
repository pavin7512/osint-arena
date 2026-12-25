"""Automatic scoring, best-attempt policy, private leaderboard and reports tests."""
from __future__ import annotations

import uuid
from datetime import timedelta

from app.database.base import utcnow
from app.database.session import SessionLocal
from app.models import Submission
from tests.conftest import (
    API,
    configure_and_start,
    create_challenge,
    create_evaluation,
    create_judge,
    create_participant,
    finalize_evaluation,
    leaderboard,
    submit_attempt,
)


def _score_80_evidence_heavy() -> dict[str, float]:
    return {
        "correct_identification": 25,
        "geographical_accuracy": 15,
        "evidence_verification": 20,
        "investigation_methodology": 10,
        "time_management": 5,
        "submission_quality": 5,
    }  # 80 total: evidence 20, geographical accuracy 15


def test_highest_valid_evaluated_attempt_counts_once(client, admin_headers):
    participant = create_participant(client, admin_headers)
    judge = create_judge(client, admin_headers)
    challenge = create_challenge(client, admin_headers)
    configure_and_start(client, admin_headers, results_visible=True)

    low = submit_attempt(client, participant, challenge, methodology="First attempt used a quick visual match and one map source.")
    high = submit_attempt(client, participant, challenge, methodology="Second attempt used reverse image search, two map services and a heritage register.")

    low_scores = {
        "correct_identification": 15,
        "geographical_accuracy": 15,
        "evidence_verification": 10,
        "investigation_methodology": 10,
        "time_management": 5,
        "submission_quality": 5,
    }
    high_scores = {
        "correct_identification": 25,
        "geographical_accuracy": 25,
        "evidence_verification": 15,
        "investigation_methodology": 10,
        "time_management": 5,
        "submission_quality": 5,
    }
    low_eval = create_evaluation(client, judge, challenge, low["id"], scores=low_scores).json()
    assert low_eval["total_score"] == 60.0
    finalize_evaluation(client, admin_headers, low["id"], low_eval["id"])

    board = leaderboard(client, admin_headers)
    assert len(board["entries"]) == 1
    assert board["entries"][0]["total_score"] == 60.0
    assert board["entries"][0]["challenges_completed"] == 1
    assert board["max_available"] == 100.0

    high_eval = create_evaluation(client, judge, challenge, high["id"], scores=high_scores).json()
    assert high_eval["total_score"] == 85.0
    finalize_evaluation(client, admin_headers, high["id"], high_eval["id"])

    board = leaderboard(client, admin_headers)
    entry = board["entries"][0]
    assert entry["total_score"] == 85.0  # best attempt only, NOT 60 + 85
    assert entry["percentage"] == 85.0
    assert entry["challenges_completed"] == 1
    assert entry["evaluation_status"] == "Complete"
    assert entry["evidence_score"] == 15.0
    assert entry["geo_accuracy_score"] == 25.0

    results = client.get(f"{API}/participant/results", headers=participant["headers"]).json()
    assert results["total_score"] == 85.0
    assert results["challenges"][0]["best_score"] == 85.0
    assert results["challenges"][0]["selected_attempt"] == 2
    history = client.get(f"{API}/participant/submissions", headers=participant["headers"]).json()
    assert history["total"] == 2
    assert [item["attempt_number"] for item in history["items"]] == [2, 1]
    assert all(item["status"] == "evaluated" for item in history["items"])

    # Reversing the final decision on the best attempt falls back to the other finalised attempt.
    unfinalize = client.post(f"{API}/admin/submissions/{high['id']}/unfinalize", headers=admin_headers)
    assert unfinalize.status_code == 200
    board = leaderboard(client, admin_headers)
    assert board["entries"][0]["total_score"] == 60.0
    finalize_evaluation(client, admin_headers, high["id"], high_eval["id"])
    assert leaderboard(client, admin_headers)["entries"][0]["total_score"] == 85.0

    # Every attempt remains available for audit.
    audit = client.get(f"{API}/admin/audit-logs", headers=admin_headers, params={"page_size": 100}).json()
    score_logs = [log for log in audit["items"] if log["action"] in ("SCORE_CALCULATED", "SCORE_UPDATED", "SCORE_REMOVED")]
    assert len(score_logs) >= 3


def test_ranking_rules_and_tie_breakers(client, admin_headers):
    judge = create_judge(client, admin_headers)
    high = create_participant(client, admin_headers, name="Highest Total", username="highest", college="Alpha Institute")
    evidence_heavy = create_participant(client, admin_headers, name="Evidence Heavy", username="evidenceheavy", college="Beta College")
    early = create_participant(client, admin_headers, name="Early Submitter", username="earlysubmit", college="Gamma College")
    later = create_participant(client, admin_headers, name="Later Submitter", username="latersubmit", college="Gamma College")
    zero = create_participant(client, admin_headers, name="No Attempt", username="noattempt", college="Delta College")

    challenge = create_challenge(client, admin_headers, title="Tie Breaker Tower", max_marks=100)
    second_rubric = [
        {"key": "correct_identification", "label": "Correct identification", "max_marks": 10, "description": ""},
        {"key": "geographical_accuracy", "label": "Geographical accuracy", "max_marks": 10, "description": ""},
        {"key": "evidence_verification", "label": "Evidence verification", "max_marks": 10, "description": ""},
        {"key": "investigation_methodology", "label": "Investigation methodology", "max_marks": 10, "description": ""},
        {"key": "time_management", "label": "Time management", "max_marks": 5, "description": ""},
        {"key": "submission_quality", "label": "Submission quality", "max_marks": 5, "description": ""},
    ]
    create_challenge(client, admin_headers, title="Second Challenge for Maximum Marks", max_marks=50, evaluation_criteria=second_rubric)
    configure_and_start(client, admin_headers)

    sub_high = submit_attempt(client, high, challenge, methodology="Detailed high scoring investigation methodology.")
    sub_evidence = submit_attempt(client, evidence_heavy, challenge, methodology="Detailed evidence-focused investigation methodology.")
    sub_early = submit_attempt(client, early, challenge, methodology="Detailed early investigation methodology description.")
    sub_later = submit_attempt(client, later, challenge, methodology="Detailed later investigation methodology description.")

    # Make 'early' genuinely earlier than 'later' in server-recorded time.
    with SessionLocal() as db:
        db.get(Submission, uuid.UUID(sub_early["id"])).submitted_at = utcnow() - timedelta(days=1)
        db.get(Submission, uuid.UUID(sub_later["id"])).submitted_at = utcnow()
        db.commit()

    high_scores = {
        "correct_identification": 25,
        "geographical_accuracy": 20,
        "evidence_verification": 20,
        "investigation_methodology": 15,
        "time_management": 5,
        "submission_quality": 5,
    }
    evidence_scores = _score_80_evidence_heavy()  # 80 total, evidence 20, geo 15
    time_scores = {
        "correct_identification": 20,
        "geographical_accuracy": 25,
        "evidence_verification": 15,
        "investigation_methodology": 10,
        "time_management": 5,
        "submission_quality": 5,
    }  # 80 total, evidence 15, geo 25

    for participant, submission, scores in (
        (high, sub_high, high_scores),
        (evidence_heavy, sub_evidence, evidence_scores),
        (early, sub_early, time_scores),
        (later, sub_later, time_scores),
    ):
        evaluation = create_evaluation(client, judge, challenge, submission["id"], scores=scores).json()
        finalize_evaluation(client, admin_headers, submission["id"], evaluation["id"])

    board = leaderboard(client, admin_headers)
    entries = board["entries"]
    assert [entry["participant_code"] for entry in entries] == [
        high["code"], evidence_heavy["code"], early["code"], later["code"], zero["code"]
    ]
    assert [entry["rank"] for entry in entries] == [1, 2, 3, 4, 5]
    assert [entry["total_score"] for entry in entries] == [90.0, 80.0, 80.0, 80.0, 0.0]
    assert [entry["evidence_score"] for entry in entries[:4]] == [20.0, 20.0, 15.0, 15.0]
    assert [entry["geo_accuracy_score"] for entry in entries[:4]] == [20.0, 15.0, 25.0, 25.0]

    # Maximum available marks includes every published challenge, attempted or not.
    assert board["max_available"] == 150.0
    assert board["total_published_challenges"] == 2
    assert entries[0]["percentage"] == 60.0  # 90 / 150
    assert entries[1]["percentage"] == 53.33  # 80 / 150
    assert entries[0]["challenges_completed"] == 1
    assert entries[0]["evaluation_status"] == "In Progress"
    assert entries[4]["challenges_completed"] == 0
    assert entries[4]["evaluation_status"] == "Not Started"

    # Filtering and search keep official ranks.
    gamma = leaderboard(client, admin_headers, college="Gamma")
    assert gamma["total"] == 2
    assert [entry["participant_code"] for entry in gamma["entries"]] == [early["code"], later["code"]]
    assert [entry["rank"] for entry in gamma["entries"]] == [3, 4]
    searched = leaderboard(client, admin_headers, search=high["code"])
    assert searched["total"] == 1
    assert searched["entries"][0]["rank"] == 1

    # Custom column sorting changes display order only.
    sorted_by_code = leaderboard(client, admin_headers, sort="participant_code", order="desc")
    assert sorted_by_code["entries"][0]["participant_code"] == zero["code"]
    assert sorted_by_code["entries"][0]["rank"] == 5


def test_private_leaderboard_exports_reports_and_audit(client, admin_headers):
    participant = create_participant(client, admin_headers)
    judge = create_judge(client, admin_headers)
    challenge = create_challenge(client, admin_headers)
    configure_and_start(client, admin_headers, results_visible=True)
    submission = submit_attempt(client, participant, challenge)
    evaluation = create_evaluation(client, judge, challenge, submission["id"], overrides={"geographical_accuracy": 20}).json()
    # 25 + 20 + 20 + 15 + 10 + 5 = 95
    assert evaluation["total_score"] == 95.0
    finalize_evaluation(client, admin_headers, submission["id"], evaluation["id"])

    # Private by role: participants and judges are denied; unauthenticated callers get 401.
    for path in (
        f"{API}/admin/leaderboard",
        f"{API}/admin/leaderboard/export",
        f"{API}/admin/reports",
        f"{API}/admin/reports/export?type=leaderboard",
        f"{API}/admin/audit-logs",
    ):
        assert client.get(path, headers=participant["headers"]).status_code == 403
        assert client.get(path, headers=judge["headers"]).status_code == 403
        assert client.get(path).status_code == 401

    board = leaderboard(client, admin_headers)
    assert board["total"] == 1
    assert board["entries"][0]["participant_code"] == participant["code"]
    assert board["entries"][0]["total_score"] == 95.0
    assert board["total_published_challenges"] == 1

    export = client.get(f"{API}/admin/leaderboard/export", headers=admin_headers)
    assert export.status_code == 200
    assert export.headers["content-type"].startswith("text/csv")
    assert "attachment" in export.headers["content-disposition"]
    text = export.content.decode("utf-8-sig")
    assert "Rank,Participant ID,Participant Name,College" in text
    assert participant["code"] in text
    assert "95.00" in text

    reports = client.get(f"{API}/admin/reports", headers=admin_headers)
    assert reports.status_code == 200
    report = reports.json()
    assert report["participants_registered"] == 1
    assert report["participants_with_submissions"] == 1
    assert report["participation_rate"] == 100.0
    assert report["total_submissions"] == 1
    assert report["pending_submissions"] == 0
    assert report["evaluated_submissions"] == 1
    assert report["rejected_submissions"] == 0
    assert report["evaluation_completion_rate"] == 100.0
    assert report["total_evaluations"] == 1
    assert report["completed_evaluations"] == 1
    assert len(report["challenges"]) == 1
    challenge_report = report["challenges"][0]
    assert challenge_report["submissions"] == 1
    assert challenge_report["participants_attempted"] == 1
    assert challenge_report["finalized_submissions"] == 1
    assert challenge_report["average_score"] == 95.0
    assert challenge_report["highest_score"] == 95.0
    assert sum(bucket["count"] for bucket in report["score_distribution"]) == 1
    distribution = {bucket["label"]: bucket["count"] for bucket in report["score_distribution"]}
    assert distribution["91–100%"] == 1

    for report_type, filename_marker in (
        ("leaderboard", "photo-osint-results-"),
        ("submissions", "photo-osint-submissions-"),
        ("scores", "photo-osint-challenge-scores-"),
    ):
        exported = client.get(f"{API}/admin/reports/export", headers=admin_headers, params={"type": report_type})
        assert exported.status_code == 200, exported.text
        assert exported.headers["content-type"].startswith("text/csv")
        assert filename_marker in exported.headers["content-disposition"]
        csv_text = exported.content.decode("utf-8-sig")
        assert participant["code"] in csv_text
    assert client.get(f"{API}/admin/reports/export", headers=admin_headers, params={"type": "invalid"}).status_code == 422

    dashboard = client.get(f"{API}/admin/dashboard", headers=admin_headers)
    assert dashboard.status_code == 200
    stats = dashboard.json()
    assert stats["total_participants"] == 1
    assert stats["active_participants"] == 1
    assert stats["total_judges"] == 1
    assert stats["active_judges"] == 1
    assert stats["total_challenges"] == 1
    assert stats["published_challenges"] == 1
    assert stats["total_submissions"] == 1
    assert stats["pending_evaluations"] == 0
    assert stats["completed_evaluations"] == 1
    assert stats["rejected_submissions"] == 0
    assert stats["competition"]["status"] == "live"
    assert len(stats["recent_submissions"]) == 1
    assert stats["recent_submissions"][0]["final_score"] == 95.0

    audit_response = client.get(f"{API}/admin/audit-logs", headers=admin_headers, params={"page_size": 100})
    assert audit_response.status_code == 200
    audit = audit_response.json()
    actions = {log["action"] for log in audit["items"]}
    assert {"LEADERBOARD_EXPORTED", "REPORT_EXPORTED", "EVALUATION_FINALIZED", "SCORE_CALCULATED"} <= actions
    assert audit["total"] == len(audit["items"])

    filtered = client.get(
        f"{API}/admin/audit-logs", headers=admin_headers, params={"action": "LEADERBOARD_EXPORTED"}
    ).json()
    assert filtered["total"] >= 1
    assert all(log["action"] == "LEADERBOARD_EXPORTED" for log in filtered["items"])
    assert any(log["actor_name"] == "Arena Administrator" for log in filtered["items"])
    assert any(log["actor_role"] == "admin" for log in filtered["items"])
    assert "LEADERBOARD_EXPORTED" in audit["actions"]

    # Platform settings and admin account settings are functional.
    platform = client.get(f"{API}/admin/settings", headers=admin_headers).json()
    assert platform["admin_username"] == "arenaadmin"
    assert platform["results_visible"] is True
    updated = client.patch(f"{API}/admin/settings", headers=admin_headers, json={"results_visible": False, "participant_id_year": 2028})
    assert updated.status_code == 200
    assert updated.json()["results_visible"] is False
    assert updated.json()["participant_id_year"] == 2028
    assert client.get(f"{API}/participant/results", headers=participant["headers"]).json()["visible"] is False
