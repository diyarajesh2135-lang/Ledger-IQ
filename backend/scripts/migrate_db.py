"""Back up the LedgerIQ database, then apply pending schema migrations.

    cd backend
    python scripts/migrate_db.py            # backup + migrate the configured DATA_DIR
    python scripts/migrate_db.py --check    # report versions only, change nothing

The backup is a consistent SQLite online copy written next to the database
(data/backups/ledgeriq-<UTC timestamp>-v<old version>.db). Accounts from the legacy
data/security/users.json are imported once into the database (the JSON file is left
untouched). Only counts are printed, never record contents.
"""
import argparse
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db  # noqa: E402
from app.config import Settings, get_settings  # noqa: E402

TABLES = ("audits", "imports", "transactions", "audit_runs", "reports", "audit_reports", "gst_reconciliations")


def _version(path: Path) -> int:
    if not path.exists():
        return 0
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        return conn.execute("PRAGMA user_version").fetchone()[0]
    finally:
        conn.close()


def _counts(path: Path) -> dict:
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in TABLES + ("users",) if t in names}
    finally:
        conn.close()


def backup(path: Path) -> Path:
    target_dir = path.parent / "backups"
    target_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    target = target_dir / f"ledgeriq-{stamp}-v{_version(path)}.db"
    source = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    dest = sqlite3.connect(target)
    try:
        source.backup(dest)
    finally:
        dest.close()
        source.close()
    return target


def migrate(settings: Settings) -> dict:
    from app.services import auth_service
    path = db.db_path(settings)
    before = _version(path)
    copy = backup(path) if path.exists() else None
    counts_before = _counts(path) if path.exists() else {}
    after = db.migrate(settings)
    auth_service.list_members("__migration_probe__", settings)  # triggers the one-time account import
    counts_after = _counts(path)
    lost = {t: (n, counts_after.get(t)) for t, n in counts_before.items() if counts_after.get(t, 0) < n}
    return {"database": path.name, "version_before": before, "version_after": after, "backup": str(copy) if copy else None,
            "counts_before": counts_before, "counts_after": counts_after, "rows_lost": lost}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="report the schema version only")
    args = parser.parse_args()
    settings = get_settings()
    path = db.db_path(settings)
    latest = len(db._MIGRATIONS)
    if args.check:
        print(f"{path.name}: schema v{_version(path)} (latest v{latest})")
        return 0
    report = migrate(settings)
    print(f"{report['database']}: v{report['version_before']} -> v{report['version_after']}")
    print(f"backup: {report['backup']}")
    print(f"row counts before: {report['counts_before']}")
    print(f"row counts after:  {report['counts_after']}")
    if report["rows_lost"]:
        print(f"ERROR: rows lost {report['rows_lost']}; restore the backup", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
