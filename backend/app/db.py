"""SQLite persistence for audit runs, findings reviews, reports and LLM calls.

Why SQLite: the project previously stored everything as loose JSON files with
no transactions, uniqueness or history. SQLite ships with Python (no new
dependency or server), gives us transactions, unique/partial indexes and
foreign keys, and survives restarts. Source datasets, invoices and policy
documents keep their existing file stores; this database holds the derived,
auditable records.

Migrations are numbered and applied in order using `PRAGMA user_version`.
They only ever add tables/indexes, so existing data is never destroyed.
"""
from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from app.config import Settings, get_settings

_MIGRATIONS = [
    # 1 — audit execution records, review overlay, reports, llm metadata
    """
    CREATE TABLE IF NOT EXISTS audit_runs (
        run_id            TEXT PRIMARY KEY,
        organization_id   TEXT NOT NULL,
        dataset_id        TEXT NOT NULL,
        cache_key         TEXT NOT NULL,
        inputs_json       TEXT NOT NULL,
        status            TEXT NOT NULL CHECK (status IN ('queued','running','completed','failed')),
        current_stage     TEXT,
        stages_json       TEXT NOT NULL DEFAULT '[]',
        error_json        TEXT,
        requested_by      TEXT,
        created_at        TEXT NOT NULL,
        started_at        TEXT,
        completed_at      TEXT,
        duration_ms       INTEGER,
        result_json       TEXT,
        llm_call_count    INTEGER NOT NULL DEFAULT 0
    );
    CREATE INDEX IF NOT EXISTS ix_runs_dataset ON audit_runs (organization_id, dataset_id, created_at);
    CREATE INDEX IF NOT EXISTS ix_runs_cache ON audit_runs (cache_key, status, completed_at);
    -- At most one in-flight execution per cache identity (duplicate-submission guard).
    CREATE UNIQUE INDEX IF NOT EXISTS ux_runs_active ON audit_runs (cache_key) WHERE status IN ('queued','running');

    CREATE TABLE IF NOT EXISTS run_events (
        id        INTEGER PRIMARY KEY AUTOINCREMENT,
        run_id    TEXT NOT NULL REFERENCES audit_runs(run_id) ON DELETE CASCADE,
        at        TEXT NOT NULL,
        kind      TEXT NOT NULL,
        message   TEXT NOT NULL,
        data_json TEXT
    );
    CREATE INDEX IF NOT EXISTS ix_events_run ON run_events (run_id, id);

    CREATE TABLE IF NOT EXISTS finding_reviews (
        organization_id TEXT NOT NULL,
        dataset_id      TEXT NOT NULL,
        finding_key     TEXT NOT NULL,
        status          TEXT NOT NULL,
        comment         TEXT,
        reviewer        TEXT,
        reviewed_at     TEXT NOT NULL,
        PRIMARY KEY (organization_id, dataset_id, finding_key)
    );

    CREATE TABLE IF NOT EXISTS reports (
        report_id         TEXT PRIMARY KEY,
        run_id            TEXT NOT NULL REFERENCES audit_runs(run_id),
        organization_id   TEXT NOT NULL,
        dataset_id        TEXT NOT NULL,
        format            TEXT NOT NULL,
        template_version  TEXT NOT NULL,
        render_key        TEXT NOT NULL UNIQUE,
        path              TEXT NOT NULL,
        size_bytes        INTEGER NOT NULL,
        sha256            TEXT NOT NULL,
        created_at        TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS ix_reports_org ON reports (organization_id, created_at);

    CREATE TABLE IF NOT EXISTS llm_calls (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        run_id          TEXT REFERENCES audit_runs(run_id),
        purpose         TEXT NOT NULL,
        provider        TEXT NOT NULL,
        model           TEXT,
        prompt_version  TEXT,
        status          TEXT NOT NULL,
        attempts        INTEGER NOT NULL DEFAULT 1,
        latency_ms      INTEGER,
        input_tokens    INTEGER,
        output_tokens   INTEGER,
        cost_usd        REAL,
        error           TEXT,
        created_at      TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS ix_llm_run ON llm_calls (run_id);
    """,
    # 2 — audit workspaces, staged CSV imports, normalised transactions, review history,
    #     approved policy rules, report snapshots, assistant conversations, activity feed
    """
    CREATE TABLE IF NOT EXISTS imports (
        import_id        TEXT PRIMARY KEY,
        organization_id  TEXT NOT NULL,
        audit_id         TEXT,
        status           TEXT NOT NULL CHECK (status IN ('uploaded','validated','committed','failed','discarded')),
        filename         TEXT NOT NULL,
        file_type        TEXT NOT NULL,
        size_bytes       INTEGER NOT NULL,
        sha256           TEXT NOT NULL,
        source_path      TEXT NOT NULL,
        encoding         TEXT,
        delimiter        TEXT,
        headers_json     TEXT NOT NULL,
        row_count        INTEGER NOT NULL,
        mapping_json     TEXT,
        options_json     TEXT,
        validation_json  TEXT,
        dataset_id       TEXT,
        created_by       TEXT,
        created_at       TEXT NOT NULL,
        updated_at       TEXT NOT NULL,
        committed_at     TEXT
    );
    CREATE INDEX IF NOT EXISTS ix_imports_org ON imports (organization_id, created_at);
    CREATE INDEX IF NOT EXISTS ix_imports_sha ON imports (organization_id, sha256);

    CREATE TABLE IF NOT EXISTS transactions (
        organization_id  TEXT NOT NULL,
        dataset_id       TEXT NOT NULL,
        row_id           INTEGER NOT NULL,
        source_row       INTEGER,
        txn_date         TEXT,
        description      TEXT,
        amount           REAL,
        amount_minor     INTEGER,
        debit            REAL,
        credit           REAL,
        currency         TEXT,
        reference        TEXT,
        account          TEXT,
        counterparty     TEXT,
        category         TEXT,
        balance          REAL,
        fingerprint      TEXT,
        status           TEXT NOT NULL DEFAULT 'accepted',
        duplicate_of     TEXT,
        notes_json       TEXT,
        raw_json         TEXT,
        PRIMARY KEY (dataset_id, row_id)
    );
    CREATE INDEX IF NOT EXISTS ix_txn_org ON transactions (organization_id, dataset_id, txn_date);
    CREATE INDEX IF NOT EXISTS ix_txn_fp ON transactions (organization_id, fingerprint);

    CREATE TABLE IF NOT EXISTS audits (
        audit_id         TEXT PRIMARY KEY,
        organization_id  TEXT NOT NULL,
        name             TEXT NOT NULL,
        period_start     TEXT,
        period_end       TEXT,
        dataset_id       TEXT,
        config_json      TEXT NOT NULL DEFAULT '{}',
        created_by       TEXT,
        created_at       TEXT NOT NULL,
        updated_at       TEXT NOT NULL,
        archived         INTEGER NOT NULL DEFAULT 0
    );
    CREATE INDEX IF NOT EXISTS ix_audits_org ON audits (organization_id, archived, updated_at);

    ALTER TABLE audit_runs ADD COLUMN audit_id TEXT;
    CREATE INDEX IF NOT EXISTS ix_runs_audit ON audit_runs (audit_id, created_at);

    CREATE TABLE IF NOT EXISTS run_flags (
        run_id      TEXT NOT NULL,
        dataset_id  TEXT NOT NULL,
        row_id      INTEGER NOT NULL,
        finding_id  TEXT NOT NULL,
        severity    TEXT,
        PRIMARY KEY (run_id, row_id, finding_id)
    );
    CREATE INDEX IF NOT EXISTS ix_flags_dataset ON run_flags (dataset_id, row_id);

    CREATE TABLE IF NOT EXISTS reviews (
        organization_id    TEXT NOT NULL,
        audit_id           TEXT NOT NULL,
        finding_key        TEXT NOT NULL,
        status             TEXT NOT NULL,
        comment            TEXT,
        corrective_action  TEXT,
        reviewer           TEXT,
        reviewed_at        TEXT NOT NULL,
        PRIMARY KEY (organization_id, audit_id, finding_key)
    );
    CREATE TABLE IF NOT EXISTS review_events (
        id                 INTEGER PRIMARY KEY AUTOINCREMENT,
        organization_id    TEXT NOT NULL,
        audit_id           TEXT NOT NULL,
        finding_key        TEXT NOT NULL,
        action             TEXT NOT NULL,
        status             TEXT NOT NULL,
        previous_status    TEXT,
        comment            TEXT,
        corrective_action  TEXT,
        actor              TEXT,
        run_id             TEXT,
        at                 TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS ix_review_events ON review_events (organization_id, audit_id, finding_key, id);

    CREATE TABLE IF NOT EXISTS policy_rules (
        rule_id          TEXT PRIMARY KEY,
        organization_id  TEXT NOT NULL,
        document_id      TEXT NOT NULL,
        document_name    TEXT NOT NULL,
        kind             TEXT NOT NULL,
        lower_amount     REAL NOT NULL,
        upper_amount     REAL,
        requirement      TEXT,
        source_text      TEXT NOT NULL,
        source_index     INTEGER,
        status           TEXT NOT NULL CHECK (status IN ('proposed','approved','rejected','superseded')),
        version          INTEGER NOT NULL DEFAULT 1,
        derived_from     TEXT,
        note             TEXT,
        created_at       TEXT NOT NULL,
        reviewed_by      TEXT,
        reviewed_at      TEXT
    );
    CREATE INDEX IF NOT EXISTS ix_policy_rules_org ON policy_rules (organization_id, status);

    CREATE TABLE IF NOT EXISTS audit_reports (
        report_id         TEXT PRIMARY KEY,
        organization_id   TEXT NOT NULL,
        audit_id          TEXT NOT NULL,
        run_id            TEXT NOT NULL,
        dataset_id        TEXT NOT NULL,
        title             TEXT NOT NULL,
        snapshot_key      TEXT NOT NULL UNIQUE,
        snapshot_json     TEXT NOT NULL,
        counts_json       TEXT,
        period_start      TEXT,
        period_end        TEXT,
        created_by        TEXT,
        created_at        TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS ix_audit_reports_org ON audit_reports (organization_id, created_at);
    ALTER TABLE reports ADD COLUMN audit_report_id TEXT;

    CREATE TABLE IF NOT EXISTS conversations (
        conversation_id  TEXT PRIMARY KEY,
        organization_id  TEXT NOT NULL,
        user_id          TEXT NOT NULL,
        audit_id         TEXT,
        title            TEXT,
        created_at       TEXT NOT NULL,
        updated_at       TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS ix_conversations_user ON conversations (organization_id, user_id, updated_at);
    CREATE TABLE IF NOT EXISTS messages (
        id               INTEGER PRIMARY KEY AUTOINCREMENT,
        conversation_id  TEXT NOT NULL REFERENCES conversations(conversation_id) ON DELETE CASCADE,
        role             TEXT NOT NULL,
        content          TEXT NOT NULL,
        payload_json     TEXT,
        created_at       TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS ix_messages_conv ON messages (conversation_id, id);

    CREATE TABLE IF NOT EXISTS activity (
        id               INTEGER PRIMARY KEY AUTOINCREMENT,
        organization_id  TEXT NOT NULL,
        actor            TEXT,
        kind             TEXT NOT NULL,
        subject_type     TEXT,
        subject_id       TEXT,
        audit_id         TEXT,
        summary          TEXT NOT NULL,
        at               TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS ix_activity_org ON activity (organization_id, id);

    ALTER TABLE llm_calls ADD COLUMN organization_id TEXT;
    """,
    # v3: CA tools — GST ITC reconciliations, ledger mapping rules/overrides and Tally export settings.
    """
    CREATE TABLE IF NOT EXISTS gst_reconciliations (
        recon_id         TEXT PRIMARY KEY,
        organization_id  TEXT NOT NULL,
        name             TEXT NOT NULL,
        period           TEXT,
        books_filename   TEXT NOT NULL,
        gstr2b_filename  TEXT NOT NULL,
        options_json     TEXT NOT NULL,
        summary_json     TEXT NOT NULL,
        result_json      TEXT NOT NULL,
        created_by       TEXT,
        created_at       TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS ix_gst_org ON gst_reconciliations (organization_id, created_at);

    CREATE TABLE IF NOT EXISTS ledger_rules (
        rule_id          TEXT PRIMARY KEY,
        organization_id  TEXT NOT NULL,
        pattern          TEXT NOT NULL,
        ledger           TEXT NOT NULL,
        ledger_group     TEXT NOT NULL,
        direction        TEXT NOT NULL DEFAULT 'any',
        created_by       TEXT,
        created_at       TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS ix_ledger_rules_org ON ledger_rules (organization_id);

    CREATE TABLE IF NOT EXISTS ledger_overrides (
        organization_id  TEXT NOT NULL,
        dataset_id       TEXT NOT NULL,
        row_id           INTEGER NOT NULL,
        ledger           TEXT NOT NULL,
        ledger_group     TEXT NOT NULL,
        updated_by       TEXT,
        updated_at       TEXT NOT NULL,
        PRIMARY KEY (organization_id, dataset_id, row_id)
    );

    CREATE TABLE IF NOT EXISTS ledger_settings (
        organization_id  TEXT PRIMARY KEY,
        company_name     TEXT,
        bank_ledger      TEXT,
        updated_at       TEXT NOT NULL
    );
    """,
    # v4: accounts move from data/security/users.json into the database (transactions,
    #     unique emails); organisations and admin-issued invitations. The JSON file is
    #     imported once by auth_service and left in place untouched.
    """
    CREATE TABLE IF NOT EXISTS organizations (
        organization_id  TEXT PRIMARY KEY,
        created_by       TEXT,
        created_at       TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS users (
        user_id          TEXT PRIMARY KEY,
        email            TEXT NOT NULL UNIQUE,
        password_hash    TEXT NOT NULL,
        organization_id  TEXT NOT NULL,
        role             TEXT NOT NULL,
        is_active        INTEGER NOT NULL DEFAULT 1,
        created_at       TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS ix_users_org ON users (organization_id);

    CREATE TABLE IF NOT EXISTS invitations (
        invitation_id    TEXT PRIMARY KEY,
        organization_id  TEXT NOT NULL,
        role             TEXT NOT NULL,
        email            TEXT,
        code_hash        TEXT NOT NULL UNIQUE,
        created_by       TEXT,
        created_at       TEXT NOT NULL,
        expires_at       TEXT NOT NULL,
        used_at          TEXT,
        used_by          TEXT,
        revoked_at       TEXT
    );
    CREATE INDEX IF NOT EXISTS ix_invitations_org ON invitations (organization_id, created_at);

    CREATE TABLE IF NOT EXISTS app_meta (
        key    TEXT PRIMARY KEY,
        value  TEXT NOT NULL
    );
    """,
]

_lock = threading.Lock()
_initialized: set[str] = set()


def db_path(settings: Settings | None = None) -> Path:
    settings = settings or get_settings()
    return Path(settings.DATA_DIR) / "ledgeriq.db"


def _connect(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path, timeout=30, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 30000")
    return conn


def migrate(settings: Settings | None = None) -> int:
    """Apply pending migrations. Returns the resulting schema version."""
    path = db_path(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _lock:
        conn = _connect(path)
        try:
            conn.execute("PRAGMA journal_mode = WAL")
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            for number, script in enumerate(_MIGRATIONS, start=1):
                if number > version:
                    conn.executescript("BEGIN;" + script + f"PRAGMA user_version = {number}; COMMIT;")
                    version = number
            _initialized.add(str(path))
            return version
        finally:
            conn.close()


@contextmanager
def connect(settings: Settings | None = None) -> Iterator[sqlite3.Connection]:
    """Yield a connection; migrations are applied lazily on first use."""
    path = db_path(settings)
    if str(path) not in _initialized:
        migrate(settings)
    conn = _connect(path)
    try:
        yield conn
    finally:
        conn.close()


@contextmanager
def transaction(settings: Settings | None = None) -> Iterator[sqlite3.Connection]:
    """BEGIN IMMEDIATE … COMMIT, rolling back on any exception."""
    with connect(settings) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
