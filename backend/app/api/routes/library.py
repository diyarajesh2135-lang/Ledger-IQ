"""Cross-audit views: overview, report library, transactions explorer, organisation settings, diagnostics."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import FileResponse

from app import db
from app.api.routes.workspace import audit_card, query_transactions
from app.audit import report, store, workspace
from app.audit.engine import ensure_flags
from app.config import Settings, get_settings
from app.db import connect
from app.dependencies import permissions
from app.dependencies.security import get_current_user, require_admin
from app.models.security_schemas import InvitationCreate
from app.imports.service import ensure_transactions
from app.services import auth_service, dataset_store, security_logging_service
from app.services.llm_provider import get_llm_provider

router = APIRouter(tags=["Library"])


# ---------------------------------------------------------------------------
# overview
# ---------------------------------------------------------------------------

@router.get("/overview", summary="What needs attention across your audits")
def overview(user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> Dict[str, Any]:
    org = user["organization_id"]
    cards = [audit_card(settings, user, a) for a in workspace.list_audits(settings, org)]
    open_by_severity = {"high": 0, "medium": 0, "low": 0}
    for c in cards:
        for sev, n in ((c.get("review") or {}).get("unresolved_by_severity") or {}).items():
            open_by_severity[sev] += n
    attached = {c["dataset_id"] for c in cards if c.get("dataset_id")}
    unaudited = [{"dataset_id": m["dataset_id"], "filename": m["original_filename"], "rows": m.get("row_count"), "uploaded_at": m.get("uploaded_at")}
                 for m in sorted(dataset_store.list_for_organisation(org, settings), key=lambda m: m.get("uploaded_at", ""), reverse=True)
                 if m["dataset_id"] not in attached][:5]
    return {
        "audits": cards[:8],
        "counts": {"audits": len(cards), "in_review": sum(1 for c in cards if c["stage"] == "in_review"),
                   "needs_data": sum(1 for c in cards if c["stage"] == "needs_data"), "ready_to_run": sum(1 for c in cards if c["stage"] == "ready_to_run"),
                   "running": sum(1 for c in cards if c["stage"] == "running"), "failed": sum(1 for c in cards if c["stage"] == "failed")},
        "awaiting_review": [c for c in cards if c["stage"] in ("in_review", "ready_to_run", "failed", "needs_data")][:6],
        "open_findings": open_by_severity,
        "unaudited_datasets": unaudited,
        "recent_reports": workspace.list_reports(settings, org, limit=5),
        "activity": workspace.recent_activity(settings, org, 12),
    }


# ---------------------------------------------------------------------------
# reports library
# ---------------------------------------------------------------------------

@router.get("/reports", summary="Report library")
def list_reports(audit_id: Optional[str] = None, user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> List[Dict[str, Any]]:
    return workspace.list_reports(settings, user["organization_id"], audit_id)


@router.get("/reports/{report_id}", summary="A saved report (frozen snapshot)")
def get_report(report_id: str, user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> Dict[str, Any]:
    try:
        rec = workspace.get_report(settings, report_id, user["organization_id"])
    except workspace.WorkspaceError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message) from exc
    with connect(settings) as conn:
        renditions = [dict(r) for r in conn.execute("SELECT format, template_version, size_bytes, sha256, created_at FROM reports WHERE audit_report_id = ? ORDER BY created_at",
                                                     (report_id,)).fetchall()]
    return {**rec, "renditions": renditions}


@router.get("/reports/{report_id}/download", summary="Download a saved report as PDF, CSV (findings) or JSON")
def download_report(report_id: str, format: str = Query(default="pdf", pattern="^(pdf|csv|json)$"), user=Depends(get_current_user),
                    settings: Settings = Depends(get_settings)) -> FileResponse:
    try:
        rec = workspace.get_report(settings, report_id, user["organization_id"])
        rendered = report.rendition(settings, rec, format)
    except workspace.WorkspaceError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message) from exc
    safe = re.sub(r"[^A-Za-z0-9._-]+", "-", rec["title"]).strip("-")[:80] or "report"
    return FileResponse(rendered["path"], media_type=report.FORMATS[format], filename=f"{safe}-{rec['created_at'][:10]}.{format}",
                        headers={"X-Report-Cache": "hit" if rendered["cache_hit"] else "miss", "X-Report-Id": report_id})


# ---------------------------------------------------------------------------
# datasets and transactions explorer
# ---------------------------------------------------------------------------

def _latest_runs(settings: Settings, org: str) -> Dict[str, Dict[str, Any]]:
    """dataset_id -> latest completed run of any active audit on it."""
    out: Dict[str, Dict[str, Any]] = {}
    for a in workspace.list_audits(settings, org):
        if not a.get("dataset_id"):
            continue
        run = store.latest_for_audit(settings, org, a["audit_id"], completed_only=True)
        if run and (a["dataset_id"] not in out or run["completed_at"] > out[a["dataset_id"]]["completed_at"]):
            out[a["dataset_id"]] = {**run, "audit_name": a["name"], "audit_id": a["audit_id"]}
    return out


@router.get("/library/datasets", summary="Imported datasets with the audits that use them")
def datasets(user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> List[Dict[str, Any]]:
    org = user["organization_id"]
    audits = workspace.list_audits(settings, org, include_archived=True)
    out = []
    for m in sorted(dataset_store.list_for_organisation(org, settings), key=lambda m: m.get("uploaded_at", ""), reverse=True):
        out.append({"dataset_id": m["dataset_id"], "filename": m["original_filename"], "rows": m.get("row_count"), "uploaded_at": m.get("uploaded_at"),
                    "uploaded_by": m.get("uploaded_by"), "import_id": m.get("import_id"), "period": m.get("period"),
                    "audits": [{"audit_id": a["audit_id"], "name": a["name"]} for a in audits if a.get("dataset_id") == m["dataset_id"]]})
    return out


@router.get("/transactions", summary="Search transactions across imported datasets")
def transactions(user=Depends(get_current_user), settings: Settings = Depends(get_settings),
                 dataset_id: Optional[str] = Query(default=None, pattern="^[0-9a-f]{12}$"), q: Optional[str] = Query(default=None, max_length=200),
                 date_from: Optional[str] = None, date_to: Optional[str] = None, min_amount: Optional[float] = Query(default=None, ge=0),
                 max_amount: Optional[float] = Query(default=None, ge=0), direction: Optional[str] = Query(default=None, pattern="^(in|out)$"),
                 flagged: Optional[bool] = None, sort: str = Query(default="date", pattern="^(date|amount|abs_amount|row)$"),
                 order: str = Query(default="desc", pattern="^(asc|desc)$"), offset: int = Query(default=0, ge=0),
                 limit: int = Query(default=50, ge=1, le=500)) -> Dict[str, Any]:
    org = user["organization_id"]
    metas = {m["dataset_id"]: m for m in dataset_store.list_for_organisation(org, settings)}
    ids = [dataset_id] if dataset_id else list(metas)
    if dataset_id and dataset_id not in metas:
        raise HTTPException(status_code=404, detail="Dataset not found.")
    for d in ids:
        try:
            ensure_transactions(settings, d)
        except Exception:  # noqa: BLE001 - a broken legacy file must not hide the rest
            pass
    runs = _latest_runs(settings, org)
    for r in runs.values():
        ensure_flags(settings, r)
    result = query_transactions(settings, org, dataset_ids=ids, run_ids={d: (runs.get(d) or {}).get("run_id") for d in ids}, q=q, date_from=date_from,
                                date_to=date_to, min_amount=min_amount, max_amount=max_amount, direction=direction, flagged=flagged, sort=sort, order=order,
                                offset=offset, limit=limit)
    for row in result["rows"]:
        meta = metas.get(row["dataset_id"], {})
        run = runs.get(row["dataset_id"])
        row["dataset_filename"] = meta.get("original_filename")
        row["audit_id"] = run["audit_id"] if run else None
        row["audit_name"] = run["audit_name"] if run else None
    return result


# ---------------------------------------------------------------------------
# settings: organisation, diagnostics
# ---------------------------------------------------------------------------

@router.get("/organisation", summary="Your organisation and its members")
def organisation(user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> Dict[str, Any]:
    members = auth_service.list_members(user["organization_id"], settings)
    return {"organization_id": user["organization_id"], "current_user": auth_service._safe_user(user),
            "members": members,
            "roles": {"ADMIN": "Everything, including members, invitations, security and diagnostics.",
                      "ACCOUNTANT": "Import data, map ledgers, run audits, respond to findings, export reports.",
                      "CA_AUDITOR": "Run audits, decide on findings, approve policy limits, export reports."},
            "permissions": {role: permissions.permissions_for(role) for role in auth_service.ROLES}}


@router.get("/organisation/invitations", summary="Invitations issued for your organisation (administrators)")
def invitations(user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> List[Dict[str, Any]]:
    permissions.require(user, "members.manage", "Only administrators can manage invitations.")
    return auth_service.list_invitations(user["organization_id"], settings)


@router.post("/organisation/invitations", status_code=status.HTTP_201_CREATED,
             summary="Invite someone to your organisation with a fixed role; the code is shown once")
def create_invitation(body: InvitationCreate, request: Request, user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> Dict[str, Any]:
    permissions.require(user, "members.manage", "Only administrators can invite members.")
    record = auth_service.create_invitation(user["organization_id"], body.role.value, user.get("email"), body.email, body.expires_in_days, settings)
    security_logging_service.record_event("INVITATION_CREATED", user=user, result="ALLOWED", reason="invitation issued",
                                          metadata={"role": record["role"], "invitation_id": record["invitation_id"]}, request=request, settings=settings)
    return record


@router.delete("/organisation/invitations/{invitation_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None,
               summary="Revoke an unused invitation")
def revoke_invitation(invitation_id: str, user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> None:
    permissions.require(user, "members.manage", "Only administrators can revoke invitations.")
    try:
        auth_service.revoke_invitation(user["organization_id"], invitation_id, settings)
    except auth_service.AppError as exc:
        raise HTTPException(status_code=404, detail=exc.message) from exc


@router.get("/diagnostics", summary="Technical status (administrators)")
def diagnostics(user=Depends(require_admin), settings: Settings = Depends(get_settings)) -> Dict[str, Any]:
    org = user["organization_id"]
    provider = get_llm_provider(settings)
    with connect(settings) as conn:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        runs = {r["status"]: r["n"] for r in conn.execute("SELECT status, COUNT(*) AS n FROM audit_runs WHERE organization_id = ? GROUP BY status", (org,)).fetchall()}
        failed = [{**dict(r), "error_json": None, "error": json.loads(r["error_json"]) if r["error_json"] else None} for r in conn.execute("SELECT run_id, audit_id, created_at, error_json FROM audit_runs WHERE organization_id = ? AND status = 'failed' "
                                                 "ORDER BY created_at DESC LIMIT 10", (org,)).fetchall()]
        cache_hits = conn.execute("SELECT COUNT(*) FROM run_events e JOIN audit_runs r ON r.run_id = e.run_id WHERE r.organization_id = ? AND e.kind = 'cache_hit'", (org,)).fetchone()[0]
        renders = conn.execute("SELECT COUNT(*) FROM reports WHERE organization_id = ?", (org,)).fetchone()[0]
    return {
        "database": {"schema_version": version, "path": str(Path(db.db_path(settings)).name)},
        "ai": {"enabled": provider.available, "provider": provider.provider_name if provider.available else None, "model": provider.model if provider.available else None},
        "runs": runs, "recent_failures": failed, "cache_hits": cache_hits, "report_files": renders,
        "llm": store.llm_usage(settings, org, 30),
    }
