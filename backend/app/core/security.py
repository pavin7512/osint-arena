"""Password hashing (Argon2id), password policy and JWT helpers."""
from __future__ import annotations

import secrets
import string
import uuid
from datetime import datetime, timedelta, timezone

import jwt
from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from app.core.config import get_settings

settings = get_settings()

# Argon2id with parameters suitable for a free-tier web service.
password_hasher = PasswordHasher(
    time_cost=3,
    memory_cost=65536,
    parallelism=2,
    hash_len=32,
    salt_len=16,
    type=Type.ID,
)

SPECIAL_CHARACTERS = "!@#$%^&*()-_=+"


def hash_password(password: str) -> str:
    return password_hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return password_hasher.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError, ValueError):
        return False


def password_needs_rehash(password_hash: str) -> bool:
    try:
        return password_hasher.check_needs_rehash(password_hash)
    except (InvalidHashError, ValueError):
        return False


def validate_password_strength(password: str, context_terms: list[str] | None = None) -> None:
    """Raise ValueError when a password does not meet the policy."""
    if not isinstance(password, str) or len(password) < 10:
        raise ValueError("Password must be at least 10 characters long.")
    if len(password) > 128:
        raise ValueError("Password must not be longer than 128 characters.")
    classes = [
        any(c.islower() for c in password),
        any(c.isupper() for c in password),
        any(c.isdigit() for c in password),
        any(c in SPECIAL_CHARACTERS for c in password),
    ]
    if sum(classes) < 3:
        raise ValueError(
            "Password must contain at least three of: lowercase letters, uppercase letters, numbers, special characters."
        )
    lowered = password.lower()
    for term in context_terms or []:
        term = (term or "").strip().lower()
        if len(term) >= 3 and term in lowered:
            raise ValueError("Password must not contain your name, username or email address.")


def generate_temporary_password(length: int = 16) -> str:
    """Generate a random temporary password that satisfies the password policy."""
    if length < 12:
        length = 12
    pools = [string.ascii_lowercase, string.ascii_uppercase, string.digits, SPECIAL_CHARACTERS]
    chars = [secrets.choice(pool) for pool in pools]
    all_chars = "".join(pools)
    chars.extend(secrets.choice(all_chars) for _ in range(length - len(chars)))
    # Use secrets.SystemRandom for a cryptographically strong shuffle.
    secrets.SystemRandom().shuffle(chars)
    return "".join(chars)


def create_access_token(user_id: str, role: str, token_version: int) -> tuple[str, int]:
    now = datetime.now(timezone.utc)
    expires_delta = timedelta(minutes=settings.access_token_expire_minutes)
    payload = {
        "sub": user_id,
        "role": role,
        "ver": token_version,
        "iss": settings.jwt_issuer,
        "iat": int(now.timestamp()),
        "exp": int((now + expires_delta).timestamp()),
        "jti": uuid.uuid4().hex,
    }
    token = jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm)
    return token, int(expires_delta.total_seconds())


def decode_access_token(token: str) -> dict:
    return jwt.decode(
        token,
        settings.secret_key,
        algorithms=[settings.jwt_algorithm],
        issuer=settings.jwt_issuer,
        options={"require": ["sub", "exp", "iat", "iss"]},
    )
