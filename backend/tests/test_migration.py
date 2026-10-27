"""The explicit migration command: backup first, schema v3 -> latest, no rows lost, legacy
accounts imported, and a fresh database reaches the latest version."""
import importlib.util
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from argon2 import PasswordHasher

from app import db
from app.config import Settings
from app.services import auth_service

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "migrate_db.py"


def _module():
    spec = importlib.util.spec_from_file_location("migrate_db", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _settings(tmp_path) -> Settings:
    s = Settings(DATA_DIR=tmp_path / "data", RAG_INDEX_DIR=tmp_path / "idx", RAG_DOCUMENTS_DIR=tmp_path / "docs", LOG_DIR=tmp_path / "logs",
                 UPLOAD_DIR=tmp_path / "up", PROCESSED_DIR=tmp_path / "proc")
    s.ensure_directories()
    return s


def test_v3_database_is_backed_up_and_migrated_without_losing_rows(tmp_path):
    settings = _settings(tmp_path)
    path = db.db_path(settings)
    conn = sqlite3.connect(path)
    for script in db._MIGRATIONS[:3]:
        conn.executescript(script)
    conn.execute("PRAGMA user_version = 3")
    now = datetime.now(timezone.utc).isoformat()
    conn.execute("INSERT INTO ledger_rules (rule_id, organization_id, pattern, ledger, ledger_group, created_at) VALUES (?,?,?,?,?,?)",
                 ("r1", "legacy-org", "rent", "Rent", "Indirect Expenses", now))
    conn.commit()
    conn.close()
    user = {"user_id": uuid4().hex, "email": "owner@legacy.test", "password_hash": PasswordHasher().hash("Legacy-password-1"),
            "organization_id": "legacy-org", "role": "ADMIN", "is_active": True, "created_at": now}
    (settings.DATA_DIR / "security" / "users.json").write_text(json.dumps([user]), encoding="utf-8")

    report = _module().migrate(settings)

    assert report["version_before"] == 3 and report["version_after"] == len(db._MIGRATIONS)
    assert report["rows_lost"] == {}
    assert Path(report["backup"]).exists() and _module()._version(Path(report["backup"])) == 3  # the backup is the old schema
    assert report["counts_after"]["users"] == 1
    assert auth_service.authenticate_user("owner@legacy.test", "Legacy-password-1", settings)["organization_id"] == "legacy-org"


def test_fresh_database_reaches_the_latest_version(tmp_path):
    settings = _settings(tmp_path)
    report = _module().migrate(settings)
    assert report["version_before"] == 0 and report["version_after"] == len(db._MIGRATIONS) and report["backup"] is None
