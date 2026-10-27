"""Authentication primitives: Argon2 password hashing, JWT access tokens, accounts,
organisations and invitations.

Accounts live in SQLite (migration v4): registrations run inside BEGIN IMMEDIATE with a
unique email index, so concurrent sign-ups cannot overwrite each other. Accounts from the
earlier data/security/users.json store are imported once; the file is never rewritten, and
if it cannot be read the store fails closed (503) instead of being treated as empty.

Public registration never lets the caller choose a role or join an existing organisation:
it either founds a new, unused organisation (the founder becomes its ADMIN) or redeems an
invitation issued by an ADMIN of that organisation, which fixes the role and organisation.
"""
import hashlib
import json
import re
import secrets
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import uuid4

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app import db
from app.config import Settings, get_settings
from app.core.exceptions import AppError


class AuthenticationError(AppError):
    status_code = 401


class DuplicateUserError(AppError):
    status_code = 409


class InactiveUserError(AuthenticationError):
    pass


class OrganizationExistsError(AppError):
    status_code = 409


class InvitationError(AppError):
    status_code = 403


class UserStoreUnavailableError(AppError):
    """The legacy account file exists but cannot be read; nothing is written until it is fixed."""
    status_code = 503


ROLES = ("ADMIN", "ACCOUNTANT", "CA_AUDITOR")
_PASSWORD_HASHER = PasswordHasher()
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_ORG_RE = re.compile(r"^[^\x00-\x1f\x7f]{1,128}$")
_DEV_SECRET = "development-only-secret-change-before-production"
_USER_COLUMNS = ("user_id", "email", "password_hash", "organization_id", "role", "is_active", "created_at")
# Tables whose rows prove an organisation already has data, even if it has no accounts.
_ORG_DATA_TABLES = ("audits", "imports", "transactions", "audit_runs", "gst_reconciliations", "ledger_rules",
                    "policy_rules", "conversations", "activity")

_import_lock = threading.Lock()
_imported: set[str] = set()


def _legacy_users_path(settings: Settings) -> Path:
    return settings.DATA_DIR / "security" / "users.json"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ensure_store(settings: Settings) -> None:
    """Import data/security/users.json into the database once. Fails closed on unreadable input."""
    key = str(db.db_path(settings))
    if key in _imported:
        return
    with _import_lock:
        if key in _imported:
            return
        with db.transaction(settings) as conn:
            if conn.execute("SELECT 1 FROM app_meta WHERE key = 'legacy_users_imported'").fetchone():
                _imported.add(key)
                return
            path = _legacy_users_path(settings)
            records: List[Dict[str, Any]] = []
            if path.exists():
                try:
                    records = json.loads(path.read_text(encoding="utf-8"))
                    if not isinstance(records, list) or not all(isinstance(r, dict) and all(c in r for c in _USER_COLUMNS) for r in records):
                        raise ValueError("unexpected structure")
                except (OSError, ValueError) as exc:  # JSONDecodeError is a ValueError
                    raise UserStoreUnavailableError(
                        "The account store could not be read. No accounts were changed; restore data/security/users.json from a backup.",
                    ) from exc
            for r in records:
                existing = conn.execute("SELECT user_id FROM users WHERE user_id = ? OR email = ?", (r["user_id"], r["email"].strip().lower())).fetchone()
                if existing and existing["user_id"] != r["user_id"]:
                    raise UserStoreUnavailableError("Two accounts in data/security/users.json share an email; nothing was imported.")
                if existing:
                    continue
                conn.execute("INSERT INTO users (user_id, email, password_hash, organization_id, role, is_active, created_at) VALUES (?,?,?,?,?,?,?)",
                             (r["user_id"], r["email"].strip().lower(), r["password_hash"], r["organization_id"], r["role"], 1 if r["is_active"] else 0, r["created_at"]))
                conn.execute("INSERT OR IGNORE INTO organizations (organization_id, created_by, created_at) VALUES (?,?,?)",
                             (r["organization_id"], r["email"], r["created_at"]))
            conn.execute("INSERT INTO app_meta (key, value) VALUES ('legacy_users_imported', ?)",
                         (json.dumps({"at": _now(), "source_present": path.exists(), "imported": len(records)}),))
        _imported.add(key)


def _row_to_user(row: Optional[sqlite3.Row]) -> Optional[Dict[str, Any]]:
    if row is None:
        return None
    user = {c: row[c] for c in _USER_COLUMNS}
    user["is_active"] = bool(user["is_active"])
    return user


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
        value = secrets.token_urlsafe(48)
        path.write_text(value, encoding="utf-8")
        return value
    except OSError:
        return _DEV_SECRET


def assert_production_secrets(settings: Settings) -> None:
    """Refuse to start in production without a real JWT secret (never fall back to a dev secret)."""
    if settings.ENVIRONMENT.lower() != "production":
        return
    configured = (settings.JWT_SECRET_KEY or "").strip()
    if configured in _PLACEHOLDER_SECRETS or configured == _DEV_SECRET or len(configured) < 32:
        raise RuntimeError("JWT_SECRET_KEY must be set to a random value of at least 32 characters in production.")


def _safe_user(record: Dict[str, Any]) -> Dict[str, Any]:
    return {key: record[key] for key in ("user_id", "email", "organization_id", "role", "is_active", "created_at")}


def _normalise_email(email: str) -> str:
    email = (email or "").strip().lower()
    if not _EMAIL_RE.match(email):
        raise AppError("A valid email address is required.")
    return email


def normalise_organization_id(organization_id: str) -> str:
    value = " ".join((organization_id or "").split())
    if not _ORG_RE.match(value):
        raise AppError("An organisation ID of 1–128 printable characters is required.")
    return value


def organization_exists(conn: sqlite3.Connection, organization_id: str) -> bool:
    """True if the organisation is registered, has accounts, or owns any stored data (case-insensitive)."""
    if conn.execute("SELECT 1 FROM organizations WHERE organization_id = ? COLLATE NOCASE", (organization_id,)).fetchone():
        return True
    if conn.execute("SELECT 1 FROM users WHERE organization_id = ? COLLATE NOCASE LIMIT 1", (organization_id,)).fetchone():
        return True
    for table in _ORG_DATA_TABLES:
        if conn.execute(f"SELECT 1 FROM {table} WHERE organization_id = ? COLLATE NOCASE LIMIT 1", (organization_id,)).fetchone():
            return True
    return False


def _insert_user(conn: sqlite3.Connection, email: str, password: str, organization_id: str, role: str) -> Dict[str, Any]:
    # Public paths only ever pass ADMIN (founder) or an invitation's validated role. The
    # privileged register_user() may pass other roles (tests use one); unknown roles get
    # no permissions at all (app/dependencies/permissions.py).
    record = {
        "user_id": uuid4().hex, "email": email, "password_hash": _PASSWORD_HASHER.hash(password),
        "organization_id": organization_id, "role": role, "is_active": True, "created_at": _now(),
    }
    try:
        conn.execute("INSERT INTO users (user_id, email, password_hash, organization_id, role, is_active, created_at) VALUES (?,?,?,?,?,?,?)",
                     (record["user_id"], email, record["password_hash"], organization_id, role, 1, record["created_at"]))
    except sqlite3.IntegrityError as exc:
        raise DuplicateUserError("A user with this email already exists.") from exc
    conn.execute("INSERT OR IGNORE INTO organizations (organization_id, created_by, created_at) VALUES (?,?,?)",
                 (organization_id, email, record["created_at"]))
    return record


def register_user(email: str, password: str, organization_id: str, role: str, settings: Optional[Settings] = None) -> Dict[str, Any]:
    """Privileged account creation (tests, administration scripts). Not exposed to the public API."""
    settings = settings or get_settings()
    _ensure_store(settings)
    email = _normalise_email(email)
    with db.transaction(settings) as conn:
        if conn.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
            raise DuplicateUserError("A user with this email already exists.")
        record = _insert_user(conn, email, password, organization_id.strip(), role)
    return _safe_user(record)


def _code_hash(code: str) -> str:
    return hashlib.sha256(code.strip().encode("utf-8")).hexdigest()


def register_public(email: str, password: str, organization_id: Optional[str], invite_code: Optional[str],
                    settings: Optional[Settings] = None) -> Dict[str, Any]:
    """Self-service registration: found a new organisation, or join one with an invitation code."""
    settings = settings or get_settings()
    _ensure_store(settings)
    email = _normalise_email(email)
    with db.transaction(settings) as conn:
        if conn.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
            raise DuplicateUserError("A user with this email already exists.")
        if invite_code and invite_code.strip():
            now = _now()
            inv = conn.execute("SELECT * FROM invitations WHERE code_hash = ?", (_code_hash(invite_code),)).fetchone()
            if not inv or inv["used_at"] or inv["revoked_at"] or inv["expires_at"] <= now:
                raise InvitationError("This invitation code is invalid, expired or already used.")
            if inv["email"] and inv["email"] != email:
                raise InvitationError("This invitation was issued for a different email address.")
            record = _insert_user(conn, email, password, inv["organization_id"], inv["role"])
            conn.execute("UPDATE invitations SET used_at = ?, used_by = ? WHERE invitation_id = ?", (now, email, inv["invitation_id"]))
        else:
            org = normalise_organization_id(organization_id or "")
            if organization_exists(conn, org):
                raise OrganizationExistsError(
                    "This organisation already exists. Ask one of its administrators for an invitation code.",
                    {"organization_id": org},
                )
            # The founder of a new, empty organisation administers it.
            record = _insert_user(conn, email, password, org, "ADMIN")
    return _safe_user(record)


def create_invitation(organization_id: str, role: str, created_by: str, email: Optional[str] = None, expires_in_days: int = 7,
                      settings: Optional[Settings] = None) -> Dict[str, Any]:
    """Issue a single-use invitation. The plain code is returned once; only its SHA-256 is stored."""
    settings = settings or get_settings()
    _ensure_store(settings)
    if role not in ROLES:
        raise AppError(f"Unknown role '{role}'.")
    email = _normalise_email(email) if email else None
    code = secrets.token_urlsafe(24)
    now = datetime.now(timezone.utc)
    record = {"invitation_id": uuid4().hex, "organization_id": organization_id, "role": role, "email": email,
              "created_by": created_by, "created_at": now.isoformat(), "expires_at": (now + timedelta(days=expires_in_days)).isoformat()}
    with db.transaction(settings) as conn:
        conn.execute("INSERT INTO invitations (invitation_id, organization_id, role, email, code_hash, created_by, created_at, expires_at) VALUES (?,?,?,?,?,?,?,?)",
                     (record["invitation_id"], organization_id, role, email, _code_hash(code), created_by, record["created_at"], record["expires_at"]))
    return {**record, "code": code, "used_at": None, "used_by": None, "revoked_at": None}


def list_invitations(organization_id: str, settings: Optional[Settings] = None) -> List[Dict[str, Any]]:
    settings = settings or get_settings()
    _ensure_store(settings)
    with db.connect(settings) as conn:
        rows = conn.execute("SELECT invitation_id, organization_id, role, email, created_by, created_at, expires_at, used_at, used_by, revoked_at "
                            "FROM invitations WHERE organization_id = ? ORDER BY created_at DESC", (organization_id,)).fetchall()
    return [dict(r) for r in rows]


def revoke_invitation(organization_id: str, invitation_id: str, settings: Optional[Settings] = None) -> None:
    settings = settings or get_settings()
    _ensure_store(settings)
    with db.transaction(settings) as conn:
        changed = conn.execute("UPDATE invitations SET revoked_at = ? WHERE invitation_id = ? AND organization_id = ? AND used_at IS NULL AND revoked_at IS NULL",
                               (_now(), invitation_id, organization_id)).rowcount
    if not changed:
        raise AppError("Invitation not found or no longer open.")


def list_members(organization_id: str, settings: Optional[Settings] = None) -> List[Dict[str, Any]]:
    settings = settings or get_settings()
    _ensure_store(settings)
    with db.connect(settings) as conn:
        rows = conn.execute("SELECT * FROM users WHERE organization_id = ? ORDER BY created_at", (organization_id,)).fetchall()
    return [_safe_user(_row_to_user(r)) for r in rows]


def get_user_by_email(email: str, settings: Optional[Settings] = None) -> Optional[Dict[str, Any]]:
    settings = settings or get_settings()
    _ensure_store(settings)
    with db.connect(settings) as conn:
        return _row_to_user(conn.execute("SELECT * FROM users WHERE email = ?", ((email or "").strip().lower(),)).fetchone())


def get_user(user_id: str, settings: Optional[Settings] = None) -> Optional[Dict[str, Any]]:
    settings = settings or get_settings()
    _ensure_store(settings)
    with db.connect(settings) as conn:
        return _row_to_user(conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone())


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
