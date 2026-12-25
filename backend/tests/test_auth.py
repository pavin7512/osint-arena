"""Authentication, account policy and role-based access control tests."""
from __future__ import annotations

from sqlalchemy import select

from app.database.session import SessionLocal
from app.models import User
from tests.conftest import (
    ADMIN_PASSWORD,
    ADMIN_USERNAME,
    API,
    INITIAL_PASSWORD,
    NEW_PASSWORD,
    bearer,
    create_judge,
    create_participant,
)


def test_admin_login_and_me(client, admin_headers):
    response = client.get(f"{API}/auth/me", headers=admin_headers)
    assert response.status_code == 200
    data = response.json()
    assert data["username"] == ADMIN_USERNAME
    assert data["role"] == "admin"
    assert data["is_active"] is True
    assert "password_hash" not in data

    bad = client.post(f"{API}/auth/login", json={"identifier": ADMIN_USERNAME, "password": "Wrong#Password1"})
    assert bad.status_code == 401
    assert "Invalid" in bad.json()["detail"]


def test_login_rate_limiting(client):
    identifier = "ghost@poa-arena.org"
    for _ in range(5):
        response = client.post(f"{API}/auth/login", json={"identifier": identifier, "password": "Wrong#Password1"})
        assert response.status_code == 401
    blocked = client.post(f"{API}/auth/login", json={"identifier": identifier, "password": "Wrong#Password1"})
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) >= 1


def test_disabled_account_cannot_login_and_existing_token_is_ended(client, admin_headers):
    participant = create_participant(client, admin_headers)
    disable = client.patch(
        f"{API}/admin/participants/{participant['id']}", headers=admin_headers, json={"is_active": False}
    )
    assert disable.status_code == 200
    assert disable.json()["is_active"] is False

    login = client.post(
        f"{API}/auth/login", json={"identifier": participant["username"], "password": NEW_PASSWORD}
    )
    assert login.status_code == 403
    assert "disabled" in login.json()["detail"].lower()

    old_token = client.get(f"{API}/participant/dashboard", headers=participant["headers"])
    assert old_token.status_code == 401

    enable = client.patch(
        f"{API}/admin/participants/{participant['id']}", headers=admin_headers, json={"is_active": True}
    )
    assert enable.status_code == 200
    login_again = client.post(
        f"{API}/auth/login", json={"identifier": participant["username"], "password": NEW_PASSWORD}
    )
    assert login_again.status_code == 200


def test_first_login_password_change_and_role_isolation(client, admin_headers):
    participant = create_participant(client, admin_headers, change_password=False)
    headers = participant["headers"]

    me = client.get(f"{API}/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["must_change_password"] is True

    blocked = client.get(f"{API}/participant/dashboard", headers=headers)
    assert blocked.status_code == 403
    assert blocked.json()["detail"]["code"] == "PASSWORD_CHANGE_REQUIRED"

    wrong_current = client.post(
        f"{API}/auth/change-password",
        headers=headers,
        json={"current_password": "NotMyPassword#1", "new_password": NEW_PASSWORD},
    )
    assert wrong_current.status_code == 400

    weak = client.post(
        f"{API}/auth/change-password",
        headers=headers,
        json={"current_password": INITIAL_PASSWORD, "new_password": "alllowercase123"},
    )
    assert weak.status_code == 422

    changed = client.post(
        f"{API}/auth/change-password",
        headers=headers,
        json={"current_password": INITIAL_PASSWORD, "new_password": NEW_PASSWORD},
    )
    assert changed.status_code == 200
    assert changed.json()["user"]["must_change_password"] is False
    new_headers = bearer(changed.json()["access_token"])

    # The token issued before the password change must no longer work.
    assert client.get(f"{API}/auth/me", headers=headers).status_code == 401

    assert client.get(f"{API}/participant/dashboard", headers=new_headers).status_code == 200
    assert client.get(f"{API}/admin/dashboard", headers=new_headers).status_code == 403
    assert client.get(f"{API}/judge/dashboard", headers=new_headers).status_code == 403
    assert client.get(f"{API}/admin/leaderboard", headers=new_headers).status_code == 403
    assert client.get(f"{API}/judge/submissions", headers=new_headers).status_code == 403
    assert client.get(f"{API}/participant/dashboard").status_code == 401

    # Other roles cannot use participant endpoints.
    assert client.get(f"{API}/participant/dashboard", headers=admin_headers).status_code == 403
    judge = create_judge(client, admin_headers)
    assert client.get(f"{API}/participant/dashboard", headers=judge["headers"]).status_code == 403
    assert client.get(f"{API}/admin/dashboard", headers=judge["headers"]).status_code == 403
    assert client.get(f"{API}/judge/dashboard", headers=judge["headers"]).status_code == 200


def test_logout_invalidates_token(client, admin_headers):
    logout = client.post(f"{API}/auth/logout", headers=admin_headers)
    assert logout.status_code == 200
    assert client.get(f"{API}/auth/me", headers=admin_headers).status_code == 401
    login = client.post(f"{API}/auth/login", json={"identifier": ADMIN_USERNAME, "password": ADMIN_PASSWORD})
    assert login.status_code == 200


def test_participant_codes_temporary_passwords_and_argon2id(client, admin_headers):
    first = client.post(
        f"{API}/admin/participants",
        headers=admin_headers,
        json={
            "full_name": "Generated Account One",
            "email": "generated1@students.poa-arena.org",
            "username": "generated1",
            "college": "Beta College",
        },
    )
    assert first.status_code == 201, first.text
    first_data = first.json()
    assert first_data["participant"]["participant_code"] == "POA-2026-001"
    temp_one = first_data["temporary_password"]
    assert temp_one and len(temp_one) >= 12
    assert first_data["participant"]["must_change_password"] is True

    second = client.post(
        f"{API}/admin/participants",
        headers=admin_headers,
        json={
            "full_name": "Generated Account Two",
            "email": "generated2@students.poa-arena.org",
            "username": "generated2",
            "college": "Beta College",
        },
    )
    assert second.status_code == 201
    assert second.json()["participant"]["participant_code"] == "POA-2026-002"

    # Passwords are hashed with Argon2id and never stored in plaintext.
    with SessionLocal() as db:
        user = db.execute(select(User).where(User.username == "generated1")).scalars().one()
        assert user.password_hash != temp_one
        assert user.password_hash.startswith("$argon2id$")

    login = client.post(f"{API}/auth/login", json={"identifier": "generated1", "password": temp_one})
    assert login.status_code == 200
    assert login.json()["user"]["must_change_password"] is True
    assert login.json()["user"]["participant_code"] == "POA-2026-001"

    # The participant ID year is configurable for new accounts.
    updated = client.patch(f"{API}/admin/settings", headers=admin_headers, json={"participant_id_year": 2027})
    assert updated.status_code == 200
    third = client.post(
        f"{API}/admin/participants",
        headers=admin_headers,
        json={
            "full_name": "Generated Account Three",
            "email": "generated3@students.poa-arena.org",
            "username": "generated3",
            "college": "Beta College",
        },
    )
    assert third.status_code == 201
    assert third.json()["participant"]["participant_code"] == "POA-2027-001"

    judge = client.post(
        f"{API}/admin/judges",
        headers=admin_headers,
        json={"full_name": "Generated Judge", "email": "judgegen@judges.poa-arena.org", "username": "judgegen"},
    )
    assert judge.status_code == 201
    judge_temp = judge.json()["temporary_password"]
    assert judge_temp
    judge_login = client.post(f"{API}/auth/login", json={"identifier": "judgegen", "password": judge_temp})
    assert judge_login.status_code == 200
    assert judge_login.json()["user"]["role"] == "judge"


def test_duplicate_identity_and_weak_password_are_rejected(client, admin_headers):
    payload = {
        "full_name": "Duplicate Person",
        "email": "dupe@students.poa-arena.org",
        "username": "dupeuser",
        "college": "Gamma College",
    }
    assert client.post(f"{API}/admin/participants", headers=admin_headers, json=payload).status_code == 201
    duplicate = client.post(f"{API}/admin/participants", headers=admin_headers, json=payload)
    assert duplicate.status_code == 409
    weak = dict(payload, email="weak@students.poa-arena.org", username="weakuser", password="weakpassword")
    assert client.post(f"{API}/admin/participants", headers=admin_headers, json=weak).status_code == 422
