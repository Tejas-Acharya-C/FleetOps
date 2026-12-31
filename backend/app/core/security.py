from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from jwt import InvalidTokenError

from app.core.config import get_settings

_password_hasher = PasswordHasher()

SUPPORTED_JWT_ALGORITHMS = {"HS256", "HS384", "HS512"}


def hash_password(password: str) -> str:
    """Hash a plaintext password using Argon2."""
    return _password_hasher.hash(password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a stored Argon2 hash."""
    try:
        return _password_hasher.verify(password_hash, plain_password)
    except (VerifyMismatchError, InvalidHashError, VerificationError):
        return False


def create_access_token(
    subject: UUID,
    expires_delta: timedelta | None = None,
) -> str:
    """Create a signed JWT access token containing only sub, iat, and exp."""
    settings = get_settings()
    if not settings.jwt_secret_key or len(settings.jwt_secret_key) < 16:
        raise ValueError("JWT_SECRET_KEY must be configured and at least 16 characters.")
    if settings.jwt_algorithm not in SUPPORTED_JWT_ALGORITHMS:
        raise ValueError(f"Unsupported JWT algorithm: {settings.jwt_algorithm}")

    now = datetime.now(UTC)
    expire = now + (
        expires_delta
        if expires_delta is not None
        else timedelta(minutes=settings.jwt_access_token_expire_minutes)
    )
    payload: dict[str, Any] = {
        "sub": str(subject),
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
    }
    return jwt.encode(
        payload,
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )


def decode_access_token(token: str) -> dict[str, Any]:
    """Decode and validate a JWT access token."""
    settings = get_settings()
    if not settings.jwt_secret_key or len(settings.jwt_secret_key) < 16:
        raise ValueError("JWT_SECRET_KEY must be configured and at least 16 characters.")
    if settings.jwt_algorithm not in SUPPORTED_JWT_ALGORITHMS:
        raise ValueError(f"Unsupported JWT algorithm: {settings.jwt_algorithm}")

    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
            options={"require": ["sub", "iat", "exp"]},
        )
    except InvalidTokenError as exc:
        raise ValueError("Invalid or expired access token.") from exc

    return payload
