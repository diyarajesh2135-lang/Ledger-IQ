"""Repository for audit runs, events, reviews, reports and LLM call records."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from uuid import uuid4

from app.config import Settings
from app.db import connect, transaction

ACTIVE = ("queued", "running")


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _row(row: Optional[sqlite3.Row]) -> Optional[Dict[str, Any]]:
    if row is None:
        return None
    data = dict(row)
    for key in ("inputs_json", "stages_json", "error_json", "result_json"):
        if key in data:
            raw = data.pop(key)
            data[key[:-5]] = json.loads(raw) if raw else None
    return data


# ---------------------------------------------------------------------------
# runs
# ---------------------------------------------------------------------------

class DuplicateActiveRun(Exception):
    """Another run with the same cache identity is already queued or running."""


def create_run(settings: Settings, *, organization_id: str, dataset_id: str, cache_key: str,
               inputs: Dict[str, Any], requested_by: Optional[str], audit_id: Optional[str] = None) -> Dict[str, Any]:
    run_id = uuid4().hex
    try:
        with transaction(settings) as conn:
            conn.execute(
                "INSERT INTO audit_runs (run_id, organization_id, dataset_id, cache_key, inputs_json, status, "
                "requested_by, created_at, audit_id) VALUES (?,?,?,?,?, 'queued', ?, ?, ?)",
                (run_id, organization_id, dataset_id, cache_key, json.dumps(inputs, sort_keys=True), requested_by, now(), audit_id),
            )
    except sqlite3.IntegrityError as exc:
        raise DuplicateActiveRun(cache_key) from exc
    add_event(settings, run_id, "queued", "Audit queued.")
    return get_run(settings, run_id)


def get_run(settings: Settings, run_id: str, organization_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    with connect(settings) as conn:
        if organization_id is None:
            row = conn.execute("SELECT * FROM audit_runs WHERE run_id = ?", (run_id,)).fetchone()
        else:
            row = conn.execute("SELECT * FROM audit_runs WHERE run_id = ? AND organization_id = ?", (run_id, organization_id)).fetchone()
    return _row(row)


def find_completed(settings: Settings, cache_key: str) -> Optional[Dict[str, Any]]:
    with connect(settings) as conn:
        row = conn.execute(
            "SELECT * FROM audit_runs WHERE cache_key = ? AND status = 'completed' ORDER BY completed_at DESC LIMIT 1",
            (cache_key,),
        ).fetchone()
    return _row(row)


def find_active(settings: Settings, cache_key: str) -> Optional[Dict[str, Any]]:
    with connect(settings) as conn:
        row = conn.execute("SELECT * FROM audit_runs WHERE cache_key = ? AND status IN ('queued','running')", (cache_key,)).fetchone()
    return _row(row)


def latest_for_dataset(settings: Settings, organization_id: str, dataset_id: str, completed_only: bool = False) -> Optional[Dict[str, Any]]:
    sql = "SELECT * FROM audit_runs WHERE organization_id = ? AND dataset_id = ?"
    if completed_only:
        sql += " AND status = 'completed'"
    sql += " ORDER BY created_at DESC LIMIT 1"
    with connect(settings) as conn:
        return _row(conn.execute(sql, (organization_id, dataset_id)).fetchone())


def latest_for_audit(settings: Settings, organization_id: str, audit_id: str, completed_only: bool = False) -> Optional[Dict[str, Any]]:
    sql = "SELECT * FROM audit_runs WHERE organization_id = ? AND audit_id = ?"
    if completed_only:
        sql += " AND status = 'completed'"
    sql += " ORDER BY created_at DESC LIMIT 1"
    with connect(settings) as conn:
        return _row(conn.execute(sql, (organization_id, audit_id)).fetchone())


def list_runs(settings: Settings, organization_id: str, dataset_id: Optional[str] = None, limit: int = 50,
              audit_id: Optional[str] = None) -> List[Dict[str, Any]]:
    sql = ("SELECT run_id, audit_id, organization_id, dataset_id, cache_key, inputs_json, status, current_stage, stages_json, error_json, "
           "requested_by, created_at, started_at, completed_at, duration_ms, llm_call_count, "
           "json_extract(result_json, '$.outcome') AS outcome_json, json_extract(result_json, '$.counts') AS counts_json "
           "FROM audit_runs WHERE organization_id = ?")
    params: List[Any] = [organization_id]
    if dataset_id:
        sql += " AND dataset_id = ?"
        params.append(dataset_id)
    if audit_id:
        sql += " AND audit_id = ?"
        params.append(audit_id)
    sql += " ORDER BY created_at DESC LIMIT ?"
    params.append(limit)
    with connect(settings) as conn:
        rows = conn.execute(sql, params).fetchall()
    out = []
    for row in rows:
        data = _row(row)
        data["outcome"] = json.loads(data.pop("outcome_json")) if data.get("outcome_json") else None
        data["counts"] = json.loads(data.pop("counts_json")) if data.get("counts_json") else None
        out.append(data)
    return out


def update_run(settings: Settings, run_id: str, **fields: Any) -> None:
    columns, values = [], []
    for key, value in fields.items():
        if key in ("stages", "error", "result", "inputs"):
            columns.append(f"{key}_json = ?")
            values.append(json.dumps(value, ensure_ascii=False, default=str) if value is not None else None)
        else:
            columns.append(f"{key} = ?")
            values.append(value)
    values.append(run_id)
    with transaction(settings) as conn:
        conn.execute(f"UPDATE audit_runs SET {', '.join(columns)} WHERE run_id = ?", values)


def mark_interrupted(settings: Settings) -> int:
    """On startup: any run left queued/running was interrupted by a restart."""
    error = json.dumps({"code": "INTERRUPTED", "message": "The server restarted while this audit was running. Run it again."})
    with transaction(settings) as conn:
        cur = conn.execute(
            "UPDATE audit_runs SET status = 'failed', error_json = ?, completed_at = ? WHERE status IN ('queued','running')",
            (error, now()),
        )
        return cur.rowcount


# ---------------------------------------------------------------------------
# events (execution log)
# ---------------------------------------------------------------------------

def add_event(settings: Settings, run_id: str, kind: str, message: str, data: Optional[Dict[str, Any]] = None) -> None:
    with transaction(settings) as conn:
        conn.execute("INSERT INTO run_events (run_id, at, kind, message, data_json) VALUES (?,?,?,?,?)",
                     (run_id, now(), kind, message, json.dumps(data, default=str) if data else None))


def list_events(settings: Settings, run_id: str) -> List[Dict[str, Any]]:
    with connect(settings) as conn:
        rows = conn.execute("SELECT at, kind, message, data_json FROM run_events WHERE run_id = ? ORDER BY id", (run_id,)).fetchall()
    return [{"at": r["at"], "kind": r["kind"], "message": r["message"], "data": json.loads(r["data_json"]) if r["data_json"] else None} for r in rows]


# ---------------------------------------------------------------------------
# reviews (human decisions; survive re-runs because finding ids are stable)
# ---------------------------------------------------------------------------

def set_review(settings: Settings, organization_id: str, dataset_id: str, finding_id: str,
               status: str, comment: Optional[str], reviewer: Optional[str]) -> Dict[str, Any]:
    at = now()
    with transaction(settings) as conn:
        conn.execute(
            "INSERT INTO finding_reviews (organization_id, dataset_id, finding_key, status, comment, reviewer, reviewed_at) "
            "VALUES (?,?,?,?,?,?,?) ON CONFLICT (organization_id, dataset_id, finding_key) "
            "DO UPDATE SET status = excluded.status, comment = excluded.comment, reviewer = excluded.reviewer, reviewed_at = excluded.reviewed_at",
            (organization_id, dataset_id, finding_id, status, comment, reviewer, at),
        )
    return {"status": status, "comment": comment, "reviewer": reviewer, "reviewed_at": at}


def reviews_for(settings: Settings, organization_id: str, dataset_id: str) -> Dict[str, Dict[str, Any]]:
    with connect(settings) as conn:
        rows = conn.execute("SELECT finding_key, status, comment, reviewer, reviewed_at FROM finding_reviews "
                            "WHERE organization_id = ? AND dataset_id = ?", (organization_id, dataset_id)).fetchall()
    return {r["finding_key"]: {"status": r["status"], "comment": r["comment"], "reviewer": r["reviewer"], "reviewed_at": r["reviewed_at"]} for r in rows}


# ---------------------------------------------------------------------------
# reports
# ---------------------------------------------------------------------------

def find_report(settings: Settings, render_key: str) -> Optional[Dict[str, Any]]:
    with connect(settings) as conn:
        row = conn.execute("SELECT * FROM reports WHERE render_key = ?", (render_key,)).fetchone()
    return dict(row) if row else None


def insert_report(settings: Settings, **fields: Any) -> Dict[str, Any]:
    fields = {"report_id": uuid4().hex, "created_at": now(), **fields}
    cols = ", ".join(fields)
    marks = ", ".join("?" for _ in fields)
    with transaction(settings) as conn:
        conn.execute(f"INSERT OR IGNORE INTO reports ({cols}) VALUES ({marks})", tuple(fields.values()))
    return find_report(settings, fields["render_key"])


def list_reports(settings: Settings, organization_id: str, dataset_id: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
    sql = "SELECT report_id, run_id, dataset_id, format, template_version, size_bytes, created_at FROM reports WHERE organization_id = ?"
    params: List[Any] = [organization_id]
    if dataset_id:
        sql += " AND dataset_id = ?"
        params.append(dataset_id)
    sql += " ORDER BY created_at DESC LIMIT ?"
    params.append(limit)
    with connect(settings) as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def get_report(settings: Settings, report_id: str, organization_id: str) -> Optional[Dict[str, Any]]:
    with connect(settings) as conn:
        row = conn.execute("SELECT * FROM reports WHERE report_id = ? AND organization_id = ?", (report_id, organization_id)).fetchone()
    return dict(row) if row else None


# ---------------------------------------------------------------------------
# llm calls
# ---------------------------------------------------------------------------

def record_llm_call(settings: Settings, run_id: Optional[str], purpose: str, prompt_version: str, completion: Any,
                    organization_id: Optional[str] = None) -> None:
    with transaction(settings) as conn:
        if organization_id is None and run_id:
            row = conn.execute("SELECT organization_id FROM audit_runs WHERE run_id = ?", (run_id,)).fetchone()
            organization_id = row["organization_id"] if row else None
        conn.execute(
            "INSERT INTO llm_calls (run_id, purpose, provider, model, prompt_version, status, attempts, latency_ms, "
            "input_tokens, output_tokens, cost_usd, error, created_at, organization_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (run_id, purpose, completion.provider, completion.model, prompt_version, completion.status, completion.attempts,
             completion.latency_ms, completion.input_tokens, completion.output_tokens, completion.cost_usd, completion.error, now(), organization_id),
        )
        if run_id:
            conn.execute("UPDATE audit_runs SET llm_call_count = llm_call_count + 1 WHERE run_id = ?", (run_id,))


def llm_calls_for(settings: Settings, run_id: str) -> List[Dict[str, Any]]:
    with connect(settings) as conn:
        rows = conn.execute("SELECT purpose, provider, model, prompt_version, status, attempts, latency_ms, input_tokens, "
                            "output_tokens, cost_usd, error, created_at FROM llm_calls WHERE run_id = ? ORDER BY id", (run_id,)).fetchall()
    return [dict(r) for r in rows]


def count_llm_calls(settings: Settings) -> int:
    with connect(settings) as conn:
        return int(conn.execute("SELECT COUNT(*) FROM llm_calls").fetchone()[0])


def llm_usage(settings: Settings, organization_id: str, limit: int = 50) -> Dict[str, Any]:
    with connect(settings) as conn:
        rows = conn.execute("SELECT purpose, provider, model, prompt_version, status, attempts, latency_ms, input_tokens, output_tokens, cost_usd, error, created_at, run_id "
                            "FROM llm_calls WHERE organization_id = ? ORDER BY id DESC LIMIT ?", (organization_id, limit)).fetchall()
        totals = conn.execute("SELECT COUNT(*) AS calls, SUM(CASE WHEN status = 'GENERATED' THEN 1 ELSE 0 END) AS ok, SUM(COALESCE(cost_usd, 0)) AS cost, "
                              "SUM(COALESCE(input_tokens, 0)) AS input_tokens, SUM(COALESCE(output_tokens, 0)) AS output_tokens FROM llm_calls WHERE organization_id = ?",
                              (organization_id,)).fetchone()
    return {"recent": [dict(r) for r in rows], "totals": dict(totals)}
