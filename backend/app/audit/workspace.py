"""Repository for audit workspaces, review decisions (with history), report snapshots,
policy rules, assistant conversations and the activity feed."""
from __future__ import annotations

import json
import uuid
from typing import Any, Dict, List, Optional

from app.audit.store import now
from app.config import Settings
from app.db import connect, transaction

# ---------------------------------------------------------------------------
# audit configuration (output-affecting; part of the cache identity)
# ---------------------------------------------------------------------------

CONFIG_DEFAULTS: Dict[str, Any] = {
    "large_multiple": 5.0,          # R-TXN-01: × median of the same direction
    "large_min_amount": 10_000.0,   # R-TXN-01: ignore smaller amounts
    "duplicate_window_days": 7,     # R-DUP-01
    "duplicate_min_amount": 1_000.0,
    "document_threshold": 10_000.0, # R-DOC-01 / R-REF-01
    "supporting_documents": False,  # R-DOC-01 opt-in
    "round_amount_check": False,    # R-RND-01 opt-in
    "round_amount_min": 50_000.0,
    "fcas_check": False,            # R-TXN-05 opt-in (FCAS review prioritisation)
    "policy_checks": True,          # R-POL-01 (approved rules only)
}
CONFIG_LIMITS = {
    "large_multiple": (2.0, 100.0), "large_min_amount": (0.0, 1e12), "duplicate_window_days": (0, 90),
    "duplicate_min_amount": (0.0, 1e12), "document_threshold": (0.0, 1e12), "round_amount_min": (1_000.0, 1e12),
}


class WorkspaceError(Exception):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.message, self.status = message, status


def normalise_config(config: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    out = dict(CONFIG_DEFAULTS)
    for key, value in (config or {}).items():
        if key not in out or value is None:
            continue
        default = CONFIG_DEFAULTS[key]
        try:
            if isinstance(default, bool):
                out[key] = bool(value)
            elif isinstance(default, int):
                out[key] = int(value)
            else:
                out[key] = float(value)
        except (TypeError, ValueError) as exc:
            raise WorkspaceError(f"Invalid value for {key}.") from exc
        if key in CONFIG_LIMITS:
            lo, hi = CONFIG_LIMITS[key]
            if not lo <= out[key] <= hi:
                raise WorkspaceError(f"{key} must be between {lo:g} and {hi:g}.")
    return out


# ---------------------------------------------------------------------------
# audits
# ---------------------------------------------------------------------------

def _audit(row) -> Optional[Dict[str, Any]]:
    if row is None:
        return None
    d = dict(row)
    d["config"] = normalise_config(json.loads(d.pop("config_json") or "{}"))
    d["archived"] = bool(d["archived"])
    return d


def create_audit(settings: Settings, *, organization_id: str, name: str, period_start: Optional[str], period_end: Optional[str],
                 dataset_id: Optional[str], config: Optional[Dict[str, Any]], created_by: Optional[str]) -> Dict[str, Any]:
    name = " ".join((name or "").split())
    if not name:
        raise WorkspaceError("Give the audit a name.")
    if period_start and period_end and period_start > period_end:
        raise WorkspaceError("The period start must be on or before the period end.")
    audit_id = uuid.uuid4().hex[:16]
    with transaction(settings) as conn:
        conn.execute("INSERT INTO audits (audit_id, organization_id, name, period_start, period_end, dataset_id, config_json, created_by, created_at, updated_at) "
                     "VALUES (?,?,?,?,?,?,?,?,?,?)",
                     (audit_id, organization_id, name[:200], period_start, period_end, dataset_id, json.dumps(normalise_config(config)), created_by, now(), now()))
    return get_audit(settings, audit_id, organization_id)


def get_audit(settings: Settings, audit_id: str, organization_id: str) -> Dict[str, Any]:
    with connect(settings) as conn:
        row = conn.execute("SELECT * FROM audits WHERE audit_id = ? AND organization_id = ?", (audit_id, organization_id)).fetchone()
    audit = _audit(row)
    if audit is None:
        raise WorkspaceError("Audit not found.", 404)
    return audit


def list_audits(settings: Settings, organization_id: str, include_archived: bool = False) -> List[Dict[str, Any]]:
    sql = "SELECT * FROM audits WHERE organization_id = ?" + ("" if include_archived else " AND archived = 0") + " ORDER BY updated_at DESC"
    with connect(settings) as conn:
        return [_audit(r) for r in conn.execute(sql, (organization_id,)).fetchall()]


def update_audit(settings: Settings, audit_id: str, organization_id: str, **fields: Any) -> Dict[str, Any]:
    audit = get_audit(settings, audit_id, organization_id)
    updates: Dict[str, Any] = {}
    if "name" in fields and fields["name"] is not None:
        name = " ".join(str(fields["name"]).split())
        if not name:
            raise WorkspaceError("Give the audit a name.")
        updates["name"] = name[:200]
    for key in ("period_start", "period_end"):
        if key in fields:
            updates[key] = fields[key] or None
    start = updates.get("period_start", audit["period_start"])
    end = updates.get("period_end", audit["period_end"])
    if start and end and start > end:
        raise WorkspaceError("The period start must be on or before the period end.")
    if "config" in fields and fields["config"] is not None:
        updates["config_json"] = json.dumps(normalise_config({**audit["config"], **fields["config"]}))
    if "dataset_id" in fields:
        updates["dataset_id"] = fields["dataset_id"]
    if "archived" in fields and fields["archived"] is not None:
        updates["archived"] = 1 if fields["archived"] else 0
    if updates:
        updates["updated_at"] = now()
        with transaction(settings) as conn:
            conn.execute(f"UPDATE audits SET {', '.join(f'{k} = ?' for k in updates)} WHERE audit_id = ? AND organization_id = ?",
                         (*updates.values(), audit_id, organization_id))
    return get_audit(settings, audit_id, organization_id)


def touch_audit(settings: Settings, audit_id: str) -> None:
    with transaction(settings) as conn:
        conn.execute("UPDATE audits SET updated_at = ? WHERE audit_id = ?", (now(), audit_id))


def backfill_legacy_audits(settings: Settings) -> int:
    """Give every dataset that already has audit runs (pre-workspace) an audit workspace. Idempotent."""
    created = 0
    with connect(settings) as conn:
        rows = conn.execute("SELECT DISTINCT organization_id, dataset_id FROM audit_runs WHERE audit_id IS NULL").fetchall()
    for r in rows:
        from app.services import dataset_store
        try:
            meta = dataset_store.load_dataset_meta(r["dataset_id"], settings)
            name = f"Audit — {meta.get('original_filename', r['dataset_id'])}"
        except Exception:  # noqa: BLE001 - dataset file missing: still keep its history reachable
            name = f"Audit — dataset {r['dataset_id']}"
        with transaction(settings) as conn:
            existing = conn.execute("SELECT audit_id FROM audits WHERE organization_id = ? AND dataset_id = ? ORDER BY created_at LIMIT 1",
                                    (r["organization_id"], r["dataset_id"])).fetchone()
            if existing:
                audit_id = existing["audit_id"]
            else:
                audit_id = uuid.uuid4().hex[:16]
                conn.execute("INSERT INTO audits (audit_id, organization_id, name, dataset_id, config_json, created_by, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
                             (audit_id, r["organization_id"], name, r["dataset_id"], json.dumps(normalise_config(None)), "migration", now(), now()))
                created += 1
            conn.execute("UPDATE audit_runs SET audit_id = ? WHERE organization_id = ? AND dataset_id = ? AND audit_id IS NULL",
                         (audit_id, r["organization_id"], r["dataset_id"]))
            # carry earlier review decisions (keyed by dataset) into the audit's review table
            conn.execute("INSERT OR IGNORE INTO reviews (organization_id, audit_id, finding_key, status, comment, reviewer, reviewed_at) "
                         "SELECT organization_id, ?, finding_key, CASE status WHEN 'accepted' THEN 'reviewed' ELSE status END, comment, reviewer, reviewed_at "
                         "FROM finding_reviews WHERE organization_id = ? AND dataset_id = ?", (audit_id, r["organization_id"], r["dataset_id"]))
    return created


# ---------------------------------------------------------------------------
# reviews (current state + append-only history)
# ---------------------------------------------------------------------------

REVIEW_ACTIONS = {
    # action: (resulting status, comment required?)
    "mark_reviewed": ("reviewed", False),
    "confirm": ("confirmed", False),
    "dismiss": ("dismissed", True),
    "inconclusive": ("inconclusive", False),
    "needs_evidence": ("needs_evidence", False),
    "corrective_action": ("resolved", False),
    "reopen": ("open", False),
    "comment": (None, True),
}
REVIEW_STATUS_LABELS = {
    "open": "Open", "reviewed": "Reviewed", "confirmed": "Confirmed issue", "dismissed": "Dismissed (false positive)",
    "inconclusive": "Inconclusive", "needs_evidence": "Needs evidence", "resolved": "Resolved — corrective action recorded",
}
UNRESOLVED = ("open", "confirmed", "inconclusive", "needs_evidence")


def reviews_for_audit(settings: Settings, organization_id: str, audit_id: str) -> Dict[str, Dict[str, Any]]:
    with connect(settings) as conn:
        rows = conn.execute("SELECT finding_key, status, comment, corrective_action, reviewer, reviewed_at FROM reviews WHERE organization_id = ? AND audit_id = ?",
                            (organization_id, audit_id)).fetchall()
    return {r["finding_key"]: {k: r[k] for k in ("status", "comment", "corrective_action", "reviewer", "reviewed_at")} for r in rows}


def review_history(settings: Settings, organization_id: str, audit_id: str, finding_key: Optional[str] = None) -> List[Dict[str, Any]]:
    sql = "SELECT finding_key, action, status, previous_status, comment, corrective_action, actor, run_id, at FROM review_events WHERE organization_id = ? AND audit_id = ?"
    params: List[Any] = [organization_id, audit_id]
    if finding_key:
        sql += " AND finding_key = ?"
        params.append(finding_key)
    with connect(settings) as conn:
        return [dict(r) for r in conn.execute(sql + " ORDER BY id DESC", params).fetchall()]


def apply_review(settings: Settings, *, organization_id: str, audit_id: str, finding_key: str, action: str, comment: Optional[str],
                 corrective_action: Optional[str], actor: Optional[str], run_id: Optional[str]) -> Dict[str, Any]:
    if action not in REVIEW_ACTIONS:
        raise WorkspaceError("Unknown review action.")
    status, needs_comment = REVIEW_ACTIONS[action]
    comment = (comment or "").strip() or None
    corrective_action = (corrective_action or "").strip() or None
    if needs_comment and not comment:
        raise WorkspaceError("Dismissing a finding requires a reason." if action == "dismiss" else "Write a note first.")
    if action == "corrective_action" and not corrective_action:
        raise WorkspaceError("Describe the corrective action taken.")
    with transaction(settings) as conn:
        current = conn.execute("SELECT status, comment, corrective_action FROM reviews WHERE organization_id = ? AND audit_id = ? AND finding_key = ?",
                               (organization_id, audit_id, finding_key)).fetchone()
        previous = current["status"] if current else "open"
        if action == "reopen" and previous == "open":
            raise WorkspaceError("This finding is already open.", 409)
        new_status = status or previous
        # The current row shows the latest note and corrective action; every change is kept in review_events.
        new_comment = comment if comment is not None else (current["comment"] if current else None)
        new_corrective = corrective_action if corrective_action is not None else (current["corrective_action"] if current else None)
        at = now()
        conn.execute("INSERT INTO reviews (organization_id, audit_id, finding_key, status, comment, corrective_action, reviewer, reviewed_at) VALUES (?,?,?,?,?,?,?,?) "
                     "ON CONFLICT (organization_id, audit_id, finding_key) DO UPDATE SET status = excluded.status, comment = excluded.comment, "
                     "corrective_action = excluded.corrective_action, reviewer = excluded.reviewer, reviewed_at = excluded.reviewed_at",
                     (organization_id, audit_id, finding_key, new_status, new_comment, new_corrective, actor, at))
        conn.execute("INSERT INTO review_events (organization_id, audit_id, finding_key, action, status, previous_status, comment, corrective_action, actor, run_id, at) "
                     "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                     (organization_id, audit_id, finding_key, action, new_status, previous, comment, corrective_action, actor, run_id, at))
    return {"status": new_status, "comment": new_comment, "corrective_action": new_corrective, "reviewer": actor, "reviewed_at": at}


# ---------------------------------------------------------------------------
# activity feed
# ---------------------------------------------------------------------------

def log_activity(settings: Settings, organization_id: str, actor: Optional[str], kind: str, summary: str,
                 subject_type: Optional[str] = None, subject_id: Optional[str] = None, audit_id: Optional[str] = None) -> None:
    with transaction(settings) as conn:
        conn.execute("INSERT INTO activity (organization_id, actor, kind, subject_type, subject_id, audit_id, summary, at) VALUES (?,?,?,?,?,?,?,?)",
                     (organization_id, actor, kind, subject_type, subject_id, audit_id, summary[:300], now()))


def recent_activity(settings: Settings, organization_id: str, limit: int = 20, audit_id: Optional[str] = None) -> List[Dict[str, Any]]:
    sql = "SELECT actor, kind, subject_type, subject_id, audit_id, summary, at FROM activity WHERE organization_id = ?"
    params: List[Any] = [organization_id]
    if audit_id:
        sql += " AND audit_id = ?"
        params.append(audit_id)
    with connect(settings) as conn:
        return [dict(r) for r in conn.execute(sql + " ORDER BY id DESC LIMIT ?", (*params, limit)).fetchall()]


# ---------------------------------------------------------------------------
# report snapshots
# ---------------------------------------------------------------------------

def _report(row, with_snapshot: bool = False) -> Optional[Dict[str, Any]]:
    if row is None:
        return None
    d = dict(row)
    snap = d.pop("snapshot_json", None)
    d["counts"] = json.loads(d.pop("counts_json") or "null")
    if with_snapshot and snap:
        d["snapshot"] = json.loads(snap)
    return d


def find_report_by_key(settings: Settings, snapshot_key: str) -> Optional[Dict[str, Any]]:
    with connect(settings) as conn:
        return _report(conn.execute("SELECT * FROM audit_reports WHERE snapshot_key = ?", (snapshot_key,)).fetchone())


def insert_report(settings: Settings, **fields: Any) -> Dict[str, Any]:
    fields = {"report_id": uuid.uuid4().hex[:16], "created_at": now(), **fields}
    fields["snapshot_json"] = json.dumps(fields["snapshot_json"], ensure_ascii=False, default=str)
    fields["counts_json"] = json.dumps(fields.get("counts_json"))
    with transaction(settings) as conn:
        conn.execute(f"INSERT OR IGNORE INTO audit_reports ({', '.join(fields)}) VALUES ({', '.join('?' for _ in fields)})", tuple(fields.values()))
    return find_report_by_key(settings, fields["snapshot_key"])


def get_report(settings: Settings, report_id: str, organization_id: str, with_snapshot: bool = True) -> Dict[str, Any]:
    with connect(settings) as conn:
        row = conn.execute("SELECT * FROM audit_reports WHERE report_id = ? AND organization_id = ?", (report_id, organization_id)).fetchone()
    report = _report(row, with_snapshot)
    if report is None:
        raise WorkspaceError("Report not found.", 404)
    return report


def list_reports(settings: Settings, organization_id: str, audit_id: Optional[str] = None, limit: int = 200) -> List[Dict[str, Any]]:
    sql = ("SELECT r.report_id, r.audit_id, r.run_id, r.dataset_id, r.title, r.counts_json, r.period_start, r.period_end, r.created_by, r.created_at, "
           "a.name AS audit_name, json_extract(r.snapshot_json, '$.dataset.filename') AS dataset_filename, "
           "json_extract(r.snapshot_json, '$.versions.ruleset') AS ruleset, json_extract(r.snapshot_json, '$.outcome.label') AS outcome, "
           "json_extract(r.snapshot_json, '$.review_progress') AS review_progress "
           "FROM audit_reports r LEFT JOIN audits a ON a.audit_id = r.audit_id WHERE r.organization_id = ?")
    params: List[Any] = [organization_id]
    if audit_id:
        sql += " AND r.audit_id = ?"
        params.append(audit_id)
    with connect(settings) as conn:
        rows = conn.execute(sql + " ORDER BY r.created_at DESC LIMIT ?", (*params, limit)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["counts"] = json.loads(d.pop("counts_json") or "null")
        d["review_progress"] = json.loads(d["review_progress"]) if d.get("review_progress") else None
        out.append(d)
    return out


# ---------------------------------------------------------------------------
# policy rules
# ---------------------------------------------------------------------------

def list_policy_rules(settings: Settings, organization_id: str, document_id: Optional[str] = None, include_inactive: bool = True) -> List[Dict[str, Any]]:
    sql = "SELECT * FROM policy_rules WHERE organization_id = ?"
    params: List[Any] = [organization_id]
    if document_id:
        sql += " AND document_id = ?"
        params.append(document_id)
    if not include_inactive:
        sql += " AND status IN ('proposed','approved')"
    with connect(settings) as conn:
        return [dict(r) for r in conn.execute(sql + " ORDER BY document_name, lower_amount", params).fetchall()]


def approved_policy_rules(settings: Settings, organization_id: str) -> List[Dict[str, Any]]:
    with connect(settings) as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM policy_rules WHERE organization_id = ? AND status = 'approved' ORDER BY rule_id", (organization_id,)).fetchall()]


def get_policy_rule(settings: Settings, organization_id: str, rule_id: str) -> Dict[str, Any]:
    with connect(settings) as conn:
        row = conn.execute("SELECT * FROM policy_rules WHERE organization_id = ? AND rule_id = ?", (organization_id, rule_id)).fetchone()
    if row is None:
        raise WorkspaceError("Policy rule not found.", 404)
    return dict(row)


def insert_policy_rules(settings: Settings, rows: List[Dict[str, Any]]) -> int:
    if not rows:
        return 0
    with transaction(settings) as conn:
        for r in rows:
            conn.execute(f"INSERT OR IGNORE INTO policy_rules ({', '.join(r)}) VALUES ({', '.join('?' for _ in r)})", tuple(r.values()))
    return len(rows)


def set_policy_rule_status(settings: Settings, organization_id: str, rule_id: str, status: str, actor: Optional[str], note: Optional[str] = None) -> Dict[str, Any]:
    rule = get_policy_rule(settings, organization_id, rule_id)
    if rule["status"] == "superseded":
        raise WorkspaceError("This version was replaced by an edited version.", 409)
    with transaction(settings) as conn:
        conn.execute("UPDATE policy_rules SET status = ?, reviewed_by = ?, reviewed_at = ?, note = COALESCE(?, note) WHERE rule_id = ? AND organization_id = ?",
                     (status, actor, now(), note, rule_id, organization_id))
    return get_policy_rule(settings, organization_id, rule_id)


def revise_policy_rule(settings: Settings, organization_id: str, rule_id: str, *, lower: float, upper: Optional[float], requirement: Optional[str],
                       actor: Optional[str], note: Optional[str]) -> Dict[str, Any]:
    """Editing never overwrites: the old version is superseded and a new approved version records who changed what."""
    rule = get_policy_rule(settings, organization_id, rule_id)
    if rule["status"] == "superseded":
        raise WorkspaceError("Edit the latest version of this rule.", 409)
    if lower is None or lower < 0 or (upper is not None and upper <= lower):
        raise WorkspaceError("The upper limit must be above the lower limit.")
    new_id = f"{rule['rule_id'].split('.v')[0]}.v{rule['version'] + 1}"
    with transaction(settings) as conn:
        conn.execute("UPDATE policy_rules SET status = 'superseded' WHERE rule_id = ?", (rule_id,))
        conn.execute("INSERT INTO policy_rules (rule_id, organization_id, document_id, document_name, kind, lower_amount, upper_amount, requirement, source_text, "
                     "source_index, status, version, derived_from, note, created_at, reviewed_by, reviewed_at) VALUES (?,?,?,?,?,?,?,?,?,?, 'approved', ?,?,?,?,?,?)",
                     (new_id, organization_id, rule["document_id"], rule["document_name"], rule["kind"], float(lower), float(upper) if upper is not None else None,
                      requirement or rule["requirement"], rule["source_text"], rule["source_index"], rule["version"] + 1, rule_id, note, now(), actor, now()))
    return get_policy_rule(settings, organization_id, new_id)


def delete_document_rules(settings: Settings, organization_id: str, document_id: str) -> None:
    with transaction(settings) as conn:
        conn.execute("UPDATE policy_rules SET status = 'superseded', note = COALESCE(note, 'Source document removed.') "
                     "WHERE organization_id = ? AND document_id = ? AND status != 'superseded'", (organization_id, document_id))


# ---------------------------------------------------------------------------
# assistant conversations
# ---------------------------------------------------------------------------

def create_conversation(settings: Settings, organization_id: str, user_id: str, audit_id: Optional[str], title: Optional[str]) -> Dict[str, Any]:
    cid = uuid.uuid4().hex[:16]
    with transaction(settings) as conn:
        conn.execute("INSERT INTO conversations (conversation_id, organization_id, user_id, audit_id, title, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
                     (cid, organization_id, user_id, audit_id, title, now(), now()))
    return get_conversation(settings, cid, organization_id, user_id)


def get_conversation(settings: Settings, conversation_id: str, organization_id: str, user_id: str) -> Dict[str, Any]:
    with connect(settings) as conn:
        row = conn.execute("SELECT * FROM conversations WHERE conversation_id = ? AND organization_id = ? AND user_id = ?",
                           (conversation_id, organization_id, user_id)).fetchone()
        if row is None:
            raise WorkspaceError("Conversation not found.", 404)
        msgs = conn.execute("SELECT id, role, content, payload_json, created_at FROM messages WHERE conversation_id = ? ORDER BY id", (conversation_id,)).fetchall()
    d = dict(row)
    d["messages"] = [{"id": m["id"], "role": m["role"], "content": m["content"], "payload": json.loads(m["payload_json"]) if m["payload_json"] else None,
                      "created_at": m["created_at"]} for m in msgs]
    return d


def list_conversations(settings: Settings, organization_id: str, user_id: str, audit_id: Optional[str] = None, limit: int = 20) -> List[Dict[str, Any]]:
    sql = "SELECT conversation_id, audit_id, title, created_at, updated_at FROM conversations WHERE organization_id = ? AND user_id = ?"
    params: List[Any] = [organization_id, user_id]
    if audit_id is not None:
        sql += " AND audit_id IS ?"
        params.append(audit_id or None)
    with connect(settings) as conn:
        return [dict(r) for r in conn.execute(sql + " ORDER BY updated_at DESC LIMIT ?", (*params, limit)).fetchall()]


def add_message(settings: Settings, conversation_id: str, role: str, content: str, payload: Optional[Dict[str, Any]] = None, title: Optional[str] = None) -> Dict[str, Any]:
    at = now()
    with transaction(settings) as conn:
        cur = conn.execute("INSERT INTO messages (conversation_id, role, content, payload_json, created_at) VALUES (?,?,?,?,?)",
                           (conversation_id, role, content, json.dumps(payload, default=str) if payload else None, at))
        conn.execute("UPDATE conversations SET updated_at = ?, title = COALESCE(title, ?) WHERE conversation_id = ?", (at, title, conversation_id))
    return {"id": cur.lastrowid, "role": role, "content": content, "payload": payload, "created_at": at}
