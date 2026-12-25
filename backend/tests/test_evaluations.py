"""Judge evaluation, marking validation, multi-judge workflow and audit tests."""
from __future__ import annotations

from tests.conftest import (
    API,
    configure_and_start,
    create_challenge,
    create_evaluation,
    create_judge,
    create_participant,
    finalize_evaluation,
    full_scores,
    leaderboard,
    submit_attempt,
)


def _setup_workspace(client, admin_headers, *, participant_name="Eval Participant", participant_username="evalp"):
    participant = create_participant(client, admin_headers, name=participant_name, username=participant_username)
    judge = create_judge(client, admin_headers)
    challenge = create_challenge(client, admin_headers)
    configure_and_start(client, admin_headers)
    submission = submit_attempt(client, participant, challenge)
    return participant, judge, challenge, submission


def test_judge_evaluation_validation_finalization_and_audit(client, admin_headers):
    participant, judge, challenge, submission = _setup_workspace(client, admin_headers)

    dashboard = client.get(f"{API}/judge/dashboard", headers=judge["headers"]).json()
    assert dashboard["pending_submissions"] == 1
    assert dashboard["completed_evaluations"] == 0
    assert dashboard["assigned_challenges"][0]["submission_count"] == 1
    assert len(dashboard["pending_queue"]) == 1

    listing = client.get(f"{API}/judge/submissions", headers=judge["headers"]).json()
    assert listing["total"] == 1
    assert listing["items"][0]["my_evaluation_status"] is None

    detail = client.get(f"{API}/judge/submissions/{submission['id']}", headers=judge["headers"]).json()
    assert detail["official_answer_key"].startswith("OFFICIAL ANSWER KEY")
    assert all("official_answer" in answer for answer in detail["answers"])
    assert detail["image_url"]
    assert detail["my_evaluation"] is None
    assert detail["can_evaluate"] is True
    assert len(detail["evaluation_criteria"]) == 6

    # Partial marks can be saved as a draft.
    draft_response = create_evaluation(
        client, judge, challenge, submission["id"], overrides={"correct_identification": 20, "evidence_verification": 15}, complete=False
    )
    draft = draft_response.json()
    assert draft["status"] == "draft"
    assert draft["total_score"] == 90.0
    assert draft["is_final"] is False

    detail_after_draft = client.get(f"{API}/judge/submissions/{submission['id']}", headers=judge["headers"]).json()
    assert detail_after_draft["status"] == "under_review"
    assert detail_after_draft["my_evaluation"]["status"] == "draft"

    # Draft evaluations cannot be finalized.
    response = finalize_evaluation(client, admin_headers, submission["id"], draft["id"], expect=409)
    assert "completed" in response.json()["detail"].lower()

    evaluation_url = f"{API}/judge/evaluations/{draft['id']}"
    over_max = client.patch(evaluation_url, headers=judge["headers"], json={"criteria_scores": {**full_scores(challenge), "correct_identification": 26}})
    assert over_max.status_code == 422
    negative = client.patch(evaluation_url, headers=judge["headers"], json={"criteria_scores": {**full_scores(challenge), "time_management": -1}})
    assert negative.status_code == 422
    unknown_key = client.patch(evaluation_url, headers=judge["headers"], json={"criteria_scores": {**full_scores(challenge), "bonus": 5}})
    assert unknown_key.status_code == 422
    missing_reason = client.patch(evaluation_url, headers=judge["headers"], json={"is_suspicious": True})
    assert missing_reason.status_code == 422

    partial_scores = full_scores(
        challenge,
        {
            "geographical_accuracy": 20,
            "investigation_methodology": 12.5,
        },
    )
    # 25 + 20 + 20 + 12.5 + 10 + 5 = 92.5
    completed_response = client.patch(
        evaluation_url,
        headers=judge["headers"],
        json={"criteria_scores": partial_scores, "complete": True, "comments": "Strong evidence; methodology above average."},
    )
    assert completed_response.status_code == 200, completed_response.text
    completed = completed_response.json()
    assert completed["status"] == "completed"
    assert completed["total_score"] == 92.5
    assert completed["judge_name"]

    # Administrator sees the evaluation but it is not counting until finalised.
    admin_detail = client.get(f"{API}/admin/submissions/{submission['id']}", headers=admin_headers).json()
    assert admin_detail["status"] == "under_review"
    assert len(admin_detail["evaluations"]) == 1
    assert admin_detail["evaluations"][0]["is_final"] is False
    assert admin_detail["finalized_evaluation_id"] is None
    assert "SECRET_LANDMARK_NAME" in admin_detail["answers"][0]["official_answer"]

    no_score_yet = leaderboard(client, admin_headers)
    assert no_score_yet["entries"][0]["total_score"] == 0.0
    assert no_score_yet["entries"][0]["challenges_completed"] == 0
    assert client.get(f"{API}/participant/results", headers=participant["headers"]).json()["visible"] is False

    finalize_response = client.post(
        f"{API}/admin/submissions/{submission['id']}/finalize",
        headers=admin_headers,
        json={"evaluation_id": completed["id"]},
    )
    assert finalize_response.status_code == 200, finalize_response.text
    assert "92.50" in finalize_response.json()["message"]

    after_finalize = client.get(f"{API}/admin/submissions/{submission['id']}", headers=admin_headers).json()
    assert after_finalize["status"] == "evaluated"
    assert after_finalize["finalized_evaluation_id"] == completed["id"]
    assert after_finalize["finalized_at"] is not None
    assert after_finalize["evaluations"][0]["is_final"] is True

    # Finalising the same evaluation twice is rejected.
    finalize_evaluation(client, admin_headers, submission["id"], completed["id"], expect=409)

    history = client.get(f"{API}/judge/evaluations", headers=judge["headers"]).json()
    assert history["total"] == 1
    assert history["items"][0]["status"] == "completed"
    assert history["items"][0]["is_final"] is True
    assert history["items"][0]["total_score"] == 92.5

    board = leaderboard(client, admin_headers)
    assert board["entries"][0]["total_score"] == 92.5
    assert board["entries"][0]["challenges_completed"] == 1
    assert board["entries"][0]["percentage"] == 92.5

    # Unfinalise removes the counting score, then the judge can complete it again.
    unfinalized = client.post(f"{API}/admin/submissions/{submission['id']}/unfinalize", headers=admin_headers)
    assert unfinalized.status_code == 200
    reopened = client.get(f"{API}/admin/submissions/{submission['id']}", headers=admin_headers).json()
    assert reopened["status"] == "under_review"
    assert reopened["finalized_evaluation_id"] is None
    assert leaderboard(client, admin_headers)["entries"][0]["total_score"] == 0.0

    recompleted = client.patch(evaluation_url, headers=judge["headers"], json={"complete": True})
    assert recompleted.status_code == 200
    finalize_evaluation(client, admin_headers, submission["id"], completed["id"])
    assert leaderboard(client, admin_headers)["entries"][0]["total_score"] == 92.5

    audit = client.get(f"{API}/admin/audit-logs", headers=admin_headers, params={"page_size": 100}).json()
    actions = {log["action"] for log in audit["items"]}
    assert {"EVALUATION_COMPLETED", "EVALUATION_FINALIZED", "EVALUATION_UNFINALIZED", "SCORE_CALCULATED"} <= actions
    assert any(log["action"] == "EVALUATION_FINALIZED" and log["actor_role"] == "admin" for log in audit["items"])


def test_judge_authorization_ownership_revision_and_suspicious_flag(client, admin_headers):
    participant = create_participant(client, admin_headers, name="Conflict Participant", username="conflictp")
    judge_one = create_judge(client, admin_headers, name="Judge One", username="judgeone")
    judge_two = create_judge(client, admin_headers, name="Judge Two", username="judgetwo")
    challenge = create_challenge(client, admin_headers)
    configure_and_start(client, admin_headers)
    submission = submit_attempt(client, participant, challenge)

    # Role boundaries.
    assert client.get(f"{API}/judge/dashboard", headers=participant["headers"]).status_code == 403
    assert client.get(f"{API}/judge/submissions", headers=participant["headers"]).status_code == 403
    assert client.get(f"{API}/judge/dashboard", headers=admin_headers).status_code == 403
    assert client.get(f"{API}/admin/dashboard", headers=judge_one["headers"]).status_code == 403
    assert client.post(f"{API}/judge/evaluations", headers=participant["headers"], json={}).status_code == 403
    assert client.get(f"{API}/judge/dashboard").status_code == 401

    # A suspicious flag requires a reason.
    create_evaluation(
        client, judge_one, challenge, submission["id"], overrides={"correct_identification": 15, "geographical_accuracy": 15}, complete=False,
        is_suspicious=True, expect=422,
    )
    first_eval = create_evaluation(
        client,
        judge_one,
        challenge,
        submission["id"],
        scores=full_scores(challenge, {"correct_identification": 15, "geographical_accuracy": 15, "evidence_verification": 15, "investigation_methodology": 10, "time_management": 10, "submission_quality": 5}),
        complete=True,
        is_suspicious=True,
        suspicious_reason="Evidence links match another participant's submission.",
    ).json()
    # 15 + 15 + 15 + 10 + 10 + 5 = 70
    assert first_eval["total_score"] == 70.0
    assert first_eval["is_suspicious"] is True

    # The same judge cannot create two evaluations for one submission.
    create_evaluation(client, judge_one, challenge, submission["id"], complete=True, expect=409)

    # Another judge cannot revise the first judge's evaluation.
    forbidden = client.patch(
        f"{API}/judge/evaluations/{first_eval['id']}", headers=judge_two["headers"], json={"comments": "Not mine"}
    )
    assert forbidden.status_code == 403

    # The second judge records an independent evaluation.
    second_eval = create_evaluation(
        client, judge_two, challenge, submission["id"], overrides={"correct_identification": 20, "geographical_accuracy": 20, "evidence_verification": 15}, complete=True
    ).json()
    # 20 + 20 + 15 + 15 + 10 + 5 = 85
    assert second_eval["total_score"] == 85.0

    detail = client.get(f"{API}/admin/submissions/{submission['id']}", headers=admin_headers).json()
    assert len(detail["evaluations"]) == 2
    assert {ev["id"] for ev in detail["evaluations"]} == {first_eval["id"], second_eval["id"]}
    assert all(ev["is_final"] is False for ev in detail["evaluations"])

    # Administrator explicitly selects which evaluation counts.
    finalize_evaluation(client, admin_headers, submission["id"], second_eval["id"])
    chosen = client.get(f"{API}/admin/submissions/{submission['id']}", headers=admin_headers).json()
    assert chosen["finalized_evaluation_id"] == second_eval["id"]
    final_flags = {ev["id"]: ev["is_final"] for ev in chosen["evaluations"]}
    assert final_flags == {first_eval["id"]: False, second_eval["id"]: True}
    assert leaderboard(client, admin_headers)["entries"][0]["total_score"] == 85.0

    # The judge can revise the finalised evaluation. The score is recalculated and the change is audited.
    revised_scores = full_scores(challenge, {"correct_identification": 15, "geographical_accuracy": 15, "evidence_verification": 15, "investigation_methodology": 10, "time_management": 10, "submission_quality": 5})
    revised = client.patch(
        f"{API}/judge/evaluations/{second_eval['id']}",
        headers=judge_two["headers"],
        json={"criteria_scores": revised_scores, "comments": "Revised after re-checking the map evidence."},
    )
    assert revised.status_code == 200, revised.text
    assert revised.json()["total_score"] == 70.0
    assert revised.json()["is_final"] is True
    board = leaderboard(client, admin_headers)
    assert board["entries"][0]["total_score"] == 70.0
    assert board["entries"][0]["evidence_score"] == 15.0

    # A finalised evaluation cannot be sent back to draft by the judge.
    blocked = client.patch(f"{API}/judge/evaluations/{second_eval['id']}", headers=judge_two["headers"], json={"complete": False})
    assert blocked.status_code == 409

    # Rejecting excludes the submission; evaluations remain in the audit trail.
    rejected = client.post(
        f"{API}/admin/submissions/{submission['id']}/reject",
        headers=admin_headers,
        json={"reason": "Duplicate evidence and shared access point under review."},
    )
    assert rejected.status_code == 200
    rejected_detail = client.get(f"{API}/admin/submissions/{submission['id']}", headers=admin_headers).json()
    assert rejected_detail["status"] == "rejected"
    assert rejected_detail["finalized_evaluation_id"] is None
    assert "Duplicate evidence" in rejected_detail["rejected_reason"]
    assert len(rejected_detail["evaluations"]) == 2
    assert leaderboard(client, admin_headers)["entries"][0]["total_score"] == 0.0
    assert leaderboard(client, admin_headers)["entries"][0]["challenges_completed"] == 0

    # Rejected submissions cannot be evaluated or revised.
    assert client.patch(f"{API}/judge/evaluations/{second_eval['id']}", headers=judge_two["headers"], json={"comments": "Nope"}).status_code == 409
    create_evaluation(client, judge_one, challenge, submission["id"], complete=True, expect=409)

    # Reopen, complete the first judge's flagged evaluation, and finalise it.
    reopen = client.post(f"{API}/admin/submissions/{submission['id']}/reopen", headers=admin_headers)
    assert reopen.status_code == 200
    reopened = client.get(f"{API}/admin/submissions/{submission['id']}", headers=admin_headers).json()
    assert reopened["status"] == "under_review"
    recomplete = client.patch(f"{API}/judge/evaluations/{first_eval['id']}", headers=judge_one["headers"], json={"complete": True, "comments": "Flag reviewed by admin."})
    assert recomplete.status_code == 200
    finalize_evaluation(client, admin_headers, submission["id"], first_eval["id"])
    assert leaderboard(client, admin_headers)["entries"][0]["total_score"] == 70.0

    audit = client.get(f"{API}/admin/audit-logs", headers=admin_headers, params={"page_size": 100}).json()
    actions = {log["action"] for log in audit["items"]}
    assert {"SUBMISSION_REJECTED", "SUBMISSION_REOPENED", "EVALUATION_REVISED", "SCORE_UPDATED", "EVALUATION_FINALIZED"} <= actions
    revision_logs = [log for log in audit["items"] if log["action"] == "EVALUATION_REVISED"]
    assert any(log["details"].get("old_total") == 85.0 and log["details"].get("new_total") == 70.0 for log in revision_logs)
