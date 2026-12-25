"""Single continuous competition lifecycle, server timer and deadline tests."""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

from app.database.base import utcnow
from app.database.session import SessionLocal
from app.models import Base, CompetitionSettings, CompetitionStatus
from tests.conftest import (
    API,
    configure_and_start,
    create_challenge,
    create_participant,
    submit_attempt,
)


def _dt(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)


def test_single_competition_lifecycle_pause_resume_and_end(client, admin_headers):
    assert all("round" not in name.lower() for name in Base.metadata.tables)
    paths = client.get("/openapi.json").json()["paths"]
    assert not any("round" in path.lower() for path in paths)

    updated = client.patch(
        f"{API}/admin/competition/settings",
        headers=admin_headers,
        json={
            "name": "Inter-College Photo OSINT Championship",
            "description": "One continuous investigation session.",
            "duration_minutes": 90,
            "max_participants": 50,
            "instructions": "Use public sources only.",
            "rules": "Submit evidence for every finding.",
        },
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["duration_minutes"] == 90

    public_before = client.get(f"{API}/competition/status")
    assert public_before.status_code == 200
    assert public_before.json()["status"] == "draft"
    assert public_before.json()["remaining_seconds"] == 0
    assert public_before.json()["can_submit"] is False

    ready = client.post(f"{API}/admin/competition/ready", headers=admin_headers)
    assert ready.status_code == 200
    assert ready.json()["competition"]["status"] == "ready"

    started = client.post(f"{API}/admin/competition/start", headers=admin_headers)
    assert started.status_code == 200
    comp = started.json()["competition"]
    assert comp["status"] == "live"
    assert comp["timer_running"] is True
    assert comp["can_submit"] is True
    assert 5390 <= comp["remaining_seconds"] <= 5400
    ends_before_pause = _dt(comp["ends_at"])

    paused = client.post(f"{API}/admin/competition/pause", headers=admin_headers)
    assert paused.status_code == 200
    paused_comp = paused.json()["competition"]
    assert paused_comp["status"] == "paused"
    assert paused_comp["timer_running"] is False
    assert paused_comp["can_submit"] is False
    remaining_at_pause = paused_comp["remaining_seconds"]
    assert remaining_at_pause > 0

    time.sleep(1.2)
    while_paused = client.get(f"{API}/competition/status").json()
    assert while_paused["status"] == "paused"
    assert while_paused["remaining_seconds"] == remaining_at_pause
    assert while_paused["server_time"] != paused_comp["server_time"]

    resumed = client.post(f"{API}/admin/competition/resume", headers=admin_headers)
    assert resumed.status_code == 200
    resumed_comp = resumed.json()["competition"]
    assert resumed_comp["status"] == "live"
    assert resumed_comp["timer_running"] is True
    assert abs(resumed_comp["remaining_seconds"] - remaining_at_pause) <= 2
    ends_after_resume = _dt(resumed_comp["ends_at"])
    assert ends_after_resume - ends_before_pause >= timedelta(seconds=1)

    ended = client.post(f"{API}/admin/competition/end", headers=admin_headers)
    assert ended.status_code == 200
    ended_comp = ended.json()["competition"]
    assert ended_comp["status"] == "completed"
    assert ended_comp["remaining_seconds"] == 0
    assert ended_comp["can_submit"] is False
    assert ended_comp["paused_at"] is None

    assert client.post(f"{API}/admin/competition/start", headers=admin_headers).status_code == 409
    assert client.post(f"{API}/admin/competition/pause", headers=admin_headers).status_code == 409
    assert client.post(f"{API}/admin/competition/resume", headers=admin_headers).status_code == 409
    assert client.post(f"{API}/admin/competition/end", headers=admin_headers).status_code == 409
    assert client.get("/health").json()["status"] == "ok"


def test_timer_persists_across_requests_and_pause_blocks_submissions(client, admin_headers):
    participant = create_participant(client, admin_headers)
    challenge = create_challenge(client, admin_headers)
    configure_and_start(client, admin_headers, duration_minutes=120)

    first = client.get(f"{API}/participant/dashboard", headers=participant["headers"]).json()
    assert first["competition"]["status"] == "live"
    assert first["competition"]["can_submit"] is True
    first_remaining = first["competition"]["remaining_seconds"]
    assert 7190 <= first_remaining <= 7200
    ends_at = first["competition"]["ends_at"]

    time.sleep(1.1)
    second = client.get(f"{API}/participant/dashboard", headers=participant["headers"]).json()
    assert second["competition"]["ends_at"] == ends_at
    assert second["competition"]["remaining_seconds"] <= first_remaining
    assert second["competition"]["remaining_seconds"] >= first_remaining - 3

    paused = client.post(f"{API}/admin/competition/pause", headers=admin_headers)
    assert paused.status_code == 200
    frozen = paused.json()["competition"]["remaining_seconds"]
    time.sleep(1.1)
    after_pause = client.get(f"{API}/participant/dashboard", headers=participant["headers"]).json()
    assert after_pause["competition"]["remaining_seconds"] == frozen
    assert after_pause["competition"]["can_submit"] is False

    submit_attempt(client, participant, challenge, expect=409)

    resumed = client.post(f"{API}/admin/competition/resume", headers=admin_headers)
    assert resumed.status_code == 200
    assert abs(resumed.json()["competition"]["remaining_seconds"] - frozen) <= 2
    submit_attempt(client, participant, challenge)  # accepted again after resume


def test_server_deadline_auto_completes_and_rejects_late_submissions(client, admin_headers):
    participant = create_participant(client, admin_headers)
    challenge = create_challenge(client, admin_headers)
    configure_and_start(client, admin_headers)

    # Force the server-side deadline into the past; the browser clock is irrelevant.
    with SessionLocal() as db:
        comp = db.get(CompetitionSettings, 1)
        comp.ends_at = utcnow() - timedelta(seconds=2)
        db.commit()

    status = client.get(f"{API}/competition/status").json()
    assert status["status"] == "completed"
    assert status["remaining_seconds"] == 0
    assert status["can_submit"] is False

    late = submit_attempt(client, participant, challenge, expect=409)
    assert "ended" in late["detail"].lower()

    dashboard = client.get(f"{API}/participant/dashboard", headers=participant["headers"]).json()
    assert dashboard["competition"]["status"] == "completed"
    assert dashboard["stats"]["attempts_submitted"] == 0

    # The competition cannot be paused or resumed after automatic completion.
    assert client.post(f"{API}/admin/competition/pause", headers=admin_headers).status_code == 409
    assert client.post(f"{API}/admin/competition/resume", headers=admin_headers).status_code == 409


def test_settings_validation_after_start(client, admin_headers):
    bad_duration = client.patch(f"{API}/admin/competition/settings", headers=admin_headers, json={"duration_minutes": 1})
    assert bad_duration.status_code == 422
    bad_times = client.patch(
        f"{API}/admin/competition/settings",
        headers=admin_headers,
        json={
            "scheduled_start_at": "2026-12-24T10:00:00Z",
            "scheduled_end_at": "2026-12-24T09:00:00Z",
        },
    )
    assert bad_times.status_code == 422

    first = create_participant(client, admin_headers)
    second = create_participant(client, admin_headers)
    assert first["code"] == "POA-2026-001"
    assert second["code"] == "POA-2026-002"
    too_low = client.patch(f"{API}/admin/competition/settings", headers=admin_headers, json={"max_participants": 1})
    assert too_low.status_code == 400

    configure_and_start(client, admin_headers)
    changed = client.patch(f"{API}/admin/competition/settings", headers=admin_headers, json={"duration_minutes": 30})
    assert changed.status_code == 409
    rename = client.patch(f"{API}/admin/competition/settings", headers=admin_headers, json={"name": "Renamed Live Event"})
    assert rename.status_code == 200
    assert rename.json()["name"] == "Renamed Live Event"
