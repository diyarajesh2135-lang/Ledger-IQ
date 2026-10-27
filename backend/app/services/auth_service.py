"""Authentication primitives: Argon2 password hashing and JWT access tokens."""
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Optional
from uuid import uuid4

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.config import Settings, get_settings
from app.core.exceptions import AppError


class AuthenticationError(AppError):
    status_code = 401


class DuplicateUserError(AppError):
    status_code = 409


class InactiveUserError(AuthenticationError):
    pass


_PASSWORD_HASHER = PasswordHasher()
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_DEV_SECRET = "development-only-secret-change-before-production"


def _users_path(settings: Settings) -> Path:
    path = settings.DATA_DIR / "security" / "users.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _load_users(settings: Settings) -> list[Dict[str, Any]]:
    path = _users_path(settings)
    if not path.exists():
        return []
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []


def _save_users(users: list[Dict[str, Any]], settings: Settings) -> None:
    _users_path(settings).write_text(json.dumps(users, indent=2), encoding="utf-8")


_PLACEHOLDER_SECRETS = {"replace-with-a-long-random-secret", "change-me", ""}


def _secret(settings: Settings) -> str:
    configured = (settings.JWT_SECRET_KEY or "").strip()
    if configured and configured not in _PLACEHOLDER_SECRETS:
        return configured
    if settings.ENVIRONMENT.lower() == "production":
        raise AuthenticationError("JWT secret is not configured.")
    # Development: use a random secret generated once and kept on this machine,
    # so tokens survive restarts without anyone committing a shared secret.
    path = settings.DATA_DIR / "security" / "dev_jwt_secret"
    try:
        if path.exists():
            value = path.read_text(encoding="utf-8").strip()
            if len(value) >= 32:
                return value
        path.parent.mkdir(parents=True, exist_ok=True)
        import secrets
        value = secrets.token_urlsafe(48)
        path.write_text(value, encoding="utf-8")
        return value
    except OSError:
        return _DEV_SECRET


def _safe_user(record: Dict[str, Any]) -> Dict[str, Any]:
    return {key: record[key] for key in ("user_id", "email", "organization_id", "role", "is_active", "created_at")}


def register_user(email: str, password: str, organization_id: str, role: str, settings: Optional[Settings] = None) -> Dict[str, Any]:
    settings = settings or get_settings()
    email = email.strip().lower()
    if not _EMAIL_RE.match(email):
        raise AppError("A valid email address is required.")
    users = _load_users(settings)
    if any(user.get("email") == email for user in users):
        raise DuplicateUserError("A user with this email already exists.")
    record = {
        "user_id": uuid4().hex,
        "email": email,
        "password_hash": _PASSWORD_HASHER.hash(password),
        "organization_id": organization_id.strip(),
        "role": role,
        "is_active": True,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    users.append(record)
    _save_users(users, settings)
    return _safe_user(record)


def get_user_by_email(email: str, settings: Optional[Settings] = None) -> Optional[Dict[str, Any]]:
    settings = settings or get_settings()
    email = email.strip().lower()
    return next((user for user in _load_users(settings) if user.get("email") == email), None)


def get_user(user_id: str, settings: Optional[Settings] = None) -> Optional[Dict[str, Any]]:
    settings = settings or get_settings()
    return next((user for user in _load_users(settings) if user.get("user_id") == user_id), None)


def authenticate_user(email: str, password: str, settings: Optional[Settings] = None) -> Dict[str, Any]:
    settings = settings or get_settings()
    user = get_user_by_email(email, settings)
    if not user:
        raise AuthenticationError("Invalid email or password.")
    if not user.get("is_active", False):
        raise InactiveUserError("This user account is inactive.")
    try:
        _PASSWORD_HASHER.verify(user["password_hash"], password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        raise AuthenticationError("Invalid email or password.")
    return user


def create_access_token(user: Dict[str, Any], settings: Optional[Settings] = None) -> tuple[str, int]:
    settings = settings or get_settings()
    expires = int(settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES * 60)
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user["user_id"],
        "org": user["organization_id"],
        "role": user["role"],
        "iat": now,
        "exp": now + timedelta(seconds=expires),
    }
    return jwt.encode(payload, _secret(settings), algorithm=settings.JWT_ALGORITHM), expires


def decode_access_token(token: str, settings: Optional[Settings] = None) -> Dict[str, Any]:
    settings = settings or get_settings()
    try:
        payload = jwt.decode(token, _secret(settings), algorithms=[settings.JWT_ALGORITHM])
    except (jwt.InvalidTokenError, AuthenticationError) as exc:
        if isinstance(exc, AuthenticationError):
            raise
        raise AuthenticationError("Invalid or expired access token.") from exc
    user = get_user(str(payload.get("sub")), settings)
    if not user or not user.get("is_active", False):
        raise AuthenticationError("User account is unavailable.")
    if payload.get("org") != user.get("organization_id") or payload.get("role") != user.get("role"):
        raise AuthenticationError("Access token claims are no longer valid.")
    return user
