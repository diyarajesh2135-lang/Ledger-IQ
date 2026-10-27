"""Audit workspaces: audits, runs, findings and reviews, transactions, reconciliation, reports."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status

from app.audit import reconciliation, report, store, workspace
from app.audit.engine import AuditInputError, change_reasons, compute_inputs, ensure_flags
from app.audit.jobs import get_jobs
from app.audit.models import AuditCreate, AuditRequest, AuditUpdate, ReportCreate, ReviewAction, RunRequest
from app.config import Settings, get_settings
from app.db import connect
from app.dependencies import permissions
from app.dependencies.security import enforce_organization, get_current_user
from app.imports.service import ensure_transactions
from app.services import dataset_store

router = APIRouter(tags=["Audit workspace"])


def _can_write(user: dict, permission: str = "audit.manage") -> None:
    permissions.require(user, permission, "Your role cannot change audit records.")


def _audit(user: dict, audit_id: str, settings: Settings) -> Dict[str, Any]:
    try:
        return workspace.get_audit(settings, audit_id, user["organization_id"])
    except workspace.WorkspaceError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message) from exc


def _dataset_meta(user: dict, dataset_id: str, settings: Settings, request: Optional[Request] = None) -> Dict[str, Any]:
    try:
        meta = dataset_store.load_dataset_meta(dataset_id, settings)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=404, detail="Dataset not found.") from exc
    if not meta.get("organization_id"):
        raise HTTPException(status_code=404, detail="Dataset not found.")
    enforce_organization(meta.get("organization_id"), user, request)
    return meta


def _import_summary(settings: Settings, organization_id: str, import_id: Optional[str]) -> Optional[Dict[str, Any]]:
    if not import_id:
        return None
    with connect(settings) as conn:
        row = conn.execute("SELECT json_extract(validation_json, '$.summary') AS s FROM imports WHERE import_id = ? AND organization_id = ?",
                           (import_id, organization_id)).fetchone()
    import json
    return json.loads(row["s"]) if row and row["s"] else None


def public_inputs(inputs: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "options": inputs["options"], "versions": inputs["versions"], "ai": inputs["ai"],
        "dataset_fingerprint": inputs["dataset_sha256"][:12], "invoices_fingerprint": str(inputs.get("invoices_sha256", ""))[:12],
        "policy_rules_fingerprint": str(inputs.get("policy_rules_sha256", inputs.get("policy_corpus_sha256", "")))[:12],
    }


def run_summary(run: Dict[str, Any]) -> Dict[str, Any]:
    result = run.get("result") or {}
    return {
        "run_id": run["run_id"], "audit_id": run.get("audit_id"), "dataset_id": run["dataset_id"], "status": run["status"],
        "current_stage": run.get("current_stage"), "stages": run.get("stages") or [], "error": run.get("error"),
        "created_at": run["created_at"], "started_at": run.get("started_at"), "completed_at": run.get("completed_at"),
        "duration_ms": run.get("duration_ms"), "requested_by": run.get("requested_by"), "llm_call_count": run.get("llm_call_count", 0),
        "outcome": run.get("outcome") or result.get("outcome"), "counts": run.get("counts") or result.get("counts"),
        "inputs": public_inputs(run["inputs"]) if run.get("inputs") else None,
    }


def _audit_options(audit: Dict[str, Any]) -> Dict[str, Any]:
    return {**audit["config"], "period_start": audit["period_start"], "period_end": audit["period_end"]}


def _freshness(settings: Settings, user: dict, audit: Dict[str, Any], latest: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not latest or not audit.get("dataset_id"):
        return None
    try:
        key, inputs = compute_inputs(settings, user["organization_id"], audit["dataset_id"], _audit_options(audit), get_jobs(settings).provider_factory(),
                                     audit_id=audit["audit_id"])
    except Exception:  # noqa: BLE001 - dataset file missing etc.
        return {"up_to_date": False, "reasons": ["the source dataset is no longer available"]}
    if key == latest["cache_key"]:
        return {"up_to_date": True, "reasons": []}
    return {"up_to_date": False, "reasons": change_reasons(latest["inputs"], inputs) or ["settings changed"]}


def audit_card(settings: Settings, user: dict, audit: Dict[str, Any]) -> Dict[str, Any]:
    org = user["organization_id"]
    latest = store.latest_for_audit(settings, org, audit["audit_id"])
    completed = latest if latest and latest["status"] == "completed" else store.latest_for_audit(settings, org, audit["audit_id"], completed_only=True)
    card: Dict[str, Any] = {**audit, "latest_run": run_summary(latest) if latest else None, "dataset": None, "review": None, "outcome": None, "counts": None}
    if audit.get("dataset_id"):
        try:
            meta = dataset_store.load_dataset_meta(audit["dataset_id"], settings)
            card["dataset"] = {"dataset_id": meta["dataset_id"], "filename": meta["original_filename"], "rows": meta.get("row_count"),
                               "uploaded_at": meta.get("uploaded_at"), "import_id": meta.get("import_id"),
                               "period": meta.get("period")}
        except Exception:  # noqa: BLE001
            card["dataset"] = {"dataset_id": audit["dataset_id"], "filename": "(missing file)", "missing": True}
    if completed and completed.get("result"):
        view = report.with_reviews(completed["result"], workspace.reviews_for_audit(settings, org, audit["audit_id"]))
        card.update(outcome=view["outcome"], counts=view["counts"], review=view["review_progress"], completed_run_id=completed["run_id"])
    if not audit.get("dataset_id"):
        card["stage"] = "needs_data"
    elif latest is None:
        card["stage"] = "ready_to_run"
    elif latest["status"] in ("queued", "running"):
        card["stage"] = "running"
    elif latest["status"] == "failed" and not completed:
        card["stage"] = "failed"
    elif card["review"] and card["review"]["open"]:
        card["stage"] = "in_review"
    else:
        card["stage"] = "reviewed"
    return card


# ---------------------------------------------------------------------------
# audits
# ---------------------------------------------------------------------------

@router.get("/audits", summary="Audits in your organisation")
def list_audits(include_archived: bool = False, user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> List[Dict[str, Any]]:
    return [audit_card(settings, user, a) for a in workspace.list_audits(settings, user["organization_id"], include_archived)]


@router.post("/audits", status_code=status.HTTP_201_CREATED, summary="Create an audit")
def create_audit(body: AuditCreate, request: Request, user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> Dict[str, Any]:
    _can_write(user, "audit.manage")
    if body.dataset_id:
        _dataset_meta(user, body.dataset_id, settings, request)
    try:
        audit = workspace.create_audit(settings, organization_id=user["organization_id"], name=body.name, period_start=body.period_start,
                                       period_end=body.period_end, dataset_id=body.dataset_id,
                                       config=body.config.model_dump(exclude_none=True) if body.config else None, created_by=user.get("email"))
    except workspace.WorkspaceError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message) from exc
    workspace.log_activity(settings, user["organization_id"], user.get("email"), "audit_created", f"Created audit “{audit['name']}”", "audit", audit["audit_id"], audit["audit_id"])
    return audit_card(settings, user, audit)


@router.get("/audits/{audit_id}", summary="Audit workspace: dataset, latest result with reviews, history, reports")
def get_workspace(audit_id: str, user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> Dict[str, Any]:
    audit = _audit(user, audit_id, settings)
    org = user["organization_id"]
    card = audit_card(settings, user, audit)
    runs = store.list_runs(settings, org, audit_id=audit_id, limit=50)
    completed = store.latest_for_audit(settings, org, audit_id, completed_only=True)
    payload = {**card, "runs": [run_summary(r) for r in runs], "result": None, "freshness": _freshness(settings, user, audit, completed),
               "reports": workspace.list_reports(settings, org, audit_id), "activity": workspace.recent_activity(settings, org, 15, audit_id),
               "import": None, "rules": None}
    if card.get("dataset") and card["dataset"].get("import_id"):
        with connect(settings) as conn:
            row = conn.execute("SELECT import_id, filename, status, row_count, mapping_json, options_json, validation_json, created_at, committed_at, created_by "
                               "FROM imports WHERE import_id = ? AND organization_id = ?", (card["dataset"]["import_id"], org)).fetchone()
        if row:
            import json
            v = json.loads(row["validation_json"] or "{}")
            payload["import"] = {"import_id": row["import_id"], "filename": row["filename"], "status": row["status"], "created_at": row["created_at"],
                                 "committed_at": row["committed_at"], "created_by": row["created_by"], "mapping": json.loads(row["mapping_json"] or "{}"),
                                 "options": json.loads(row["options_json"] or "{}"), "summary": v.get("summary"), "issues": v.get("issues", []),
                                 "rejected": v.get("rejected", [])}
    if completed and completed.get("result"):
        ensure_flags(settings, completed)
        payload["result"] = report.with_reviews(completed["result"], workspace.reviews_for_audit(settings, org, audit_id))
        payload["result_run_id"] = completed["run_id"]
    return payload


@router.patch("/audits/{audit_id}", summary="Rename, change period or thresholds, attach a dataset, archive")
def update_audit(audit_id: str, body: AuditUpdate, request: Request, user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> Dict[str, Any]:
    _can_write(user, "audit.manage")
    _audit(user, audit_id, settings)
    fields = body.model_dump(exclude_unset=True)
    clear = fields.pop("clear_period", False)
    if clear:
        fields["period_start"] = fields["period_end"] = None
    if fields.get("dataset_id"):
        _dataset_meta(user, fields["dataset_id"], settings, request)
    if "config" in fields and body.config is not None:
        fields["config"] = body.config.model_dump(exclude_none=True)
    try:
        audit = workspace.update_audit(settings, audit_id, user["organization_id"], **fields)
    except workspace.WorkspaceError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message) from exc
    changed = ", ".join(k.replace("_", " ") for k in fields)
    workspace.log_activity(settings, user["organization_id"], user.get("email"), "audit_updated", f"Updated {changed} of “{audit['name']}”", "audit", audit_id, audit_id)
    return audit_card(settings, user, audit)


@router.post("/audits/{audit_id}/runs", summary="Run the audit (or reuse an identical stored result)")
def run_audit(audit_id: str, body: RunRequest, response: Response, user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> Dict[str, Any]:
    _can_write(user, "audit.run")
    audit = _audit(user, audit_id, settings)
    if not audit.get("dataset_id"):
        raise HTTPException(status_code=409, detail="Import transactions into this audit before running it.")
    ensure_transactions(settings, audit["dataset_id"])
    try:
        run, cache = get_jobs(settings).submit(organization_id=user["organization_id"], dataset_id=audit["dataset_id"], options=_audit_options(audit),
                                               requested_by=user.get("email"), regenerate=body.regenerate, audit_id=audit_id)
    except AuditInputError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    workspace.touch_audit(settings, audit_id)
    if not cache.get("hit") and not cache.get("joined"):
        workspace.log_activity(settings, user["organization_id"], user.get("email"), "run_started", f"Started a run of “{audit['name']}” — {cache['reason']}", "run", run["run_id"], audit_id)
    response.status_code = status.HTTP_200_OK if run["status"] == "completed" else status.HTTP_202_ACCEPTED
    return {"run": run_summary(run), "cache": cache}


@router.get("/runs/{run_id}", summary="Run status, stages and diagnostics")
def get_run(run_id: str, user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> Dict[str, Any]:
    run = store.get_run(settings, run_id, user["organization_id"])
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found.")
    payload = run_summary(run)
    payload["diagnostics"] = {"events": store.list_events(settings, run_id), "llm_calls": store.llm_calls_for(settings, run_id)}
    return payload


# ---------------------------------------------------------------------------
# findings and reviews
# ---------------------------------------------------------------------------

def _completed_run(settings: Settings, user: dict, audit_id: str, run_id: Optional[str] = None) -> Dict[str, Any]:
    org = user["organization_id"]
    run = store.get_run(settings, run_id, org) if run_id else store.latest_for_audit(settings, org, audit_id, completed_only=True)
    if run is None or run.get("audit_id") != audit_id or run["status"] != "completed":
        raise HTTPException(status_code=409, detail="This audit has no completed run yet.")
    return run


@router.post("/audits/{audit_id}/findings/{finding_id}/review", summary="Record a review decision (kept in the audit trail)")
def review_finding(audit_id: str, finding_id: str, body: ReviewAction, user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> Dict[str, Any]:
    _can_write(user, "finding.respond" if body.action in permissions.RESPONSE_ACTIONS else "finding.decide")
    audit = _audit(user, audit_id, settings)
    run = _completed_run(settings, user, audit_id)
    finding = next((f for f in run["result"]["findings"] if f["finding_id"] == finding_id), None)
    if finding is None:
        raise HTTPException(status_code=404, detail="Finding not found in this audit's latest run.")
    try:
        review = workspace.apply_review(settings, organization_id=user["organization_id"], audit_id=audit_id, finding_key=finding_id, action=body.action,
                                        comment=body.comment, corrective_action=body.corrective_action, actor=user.get("email"), run_id=run["run_id"])
    except workspace.WorkspaceError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message) from exc
    workspace.touch_audit(settings, audit_id)
    label = workspace.REVIEW_STATUS_LABELS.get(review["status"], review["status"])
    workspace.log_activity(settings, user["organization_id"], user.get("email"), "review",
                           f"{finding_id} → {label}" + (f": {body.comment[:80]}" if body.comment else ""), "finding", finding_id, audit_id)
    return {"finding_id": finding_id, "review": review, "history": workspace.review_history(settings, user["organization_id"], audit_id, finding_id),
            "audit_name": audit["name"]}


@router.get("/audits/{audit_id}/findings/{finding_id}/history", summary="Review history of a finding")
def finding_history(audit_id: str, finding_id: str, user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> List[Dict[str, Any]]:
    _audit(user, audit_id, settings)
    return workspace.review_history(settings, user["organization_id"], audit_id, finding_id)


# ---------------------------------------------------------------------------
# transactions
# ---------------------------------------------------------------------------

SORTS = {"date": "t.txn_date", "amount": "t.amount", "abs_amount": "abs(t.amount)", "row": "t.row_id"}


def query_transactions(settings: Settings, organization_id: str, *, dataset_ids: List[str], run_ids: Dict[str, str], q: Optional[str] = None,
                       date_from: Optional[str] = None, date_to: Optional[str] = None, min_amount: Optional[float] = None, max_amount: Optional[float] = None,
                       direction: Optional[str] = None, flagged: Optional[bool] = None, severity: Optional[str] = None, finding_id: Optional[str] = None,
                       include_skipped: bool = False, sort: str = "date", order: str = "asc", offset: int = 0, limit: int = 50) -> Dict[str, Any]:
    if not dataset_ids:
        return {"total": 0, "offset": offset, "limit": limit, "rows": [], "totals": {"inflow": 0, "outflow": 0}}
    where = ["t.organization_id = ?", f"t.dataset_id IN ({','.join('?' for _ in dataset_ids)})"]
    params: List[Any] = [organization_id, *dataset_ids]
    if not include_skipped:
        where.append("t.status = 'accepted'")
    if q:
        where.append("(lower(t.description) LIKE ? OR lower(COALESCE(t.reference,'')) LIKE ? OR lower(COALESCE(t.counterparty,'')) LIKE ? OR lower(COALESCE(t.category,'')) LIKE ?)")
        params += [f"%{q.lower()}%"] * 4
    if date_from:
        where.append("t.txn_date >= ?")
        params.append(date_from)
    if date_to:
        where.append("t.txn_date <= ?")
        params.append(date_to)
    if min_amount is not None:
        where.append("abs(t.amount) >= ?")
        params.append(min_amount)
    if max_amount is not None:
        where.append("abs(t.amount) <= ?")
        params.append(max_amount)
    if direction == "in":
        where.append("t.amount > 0")
    elif direction == "out":
        where.append("t.amount < 0")
    run_pairs = [(d, r) for d, r in run_ids.items() if r]
    flag_join = ("SELECT f.dataset_id, f.row_id, group_concat(f.finding_id, '|') AS fids, group_concat(f.severity, '|') AS sevs FROM run_flags f WHERE "
                 + (" OR ".join("(f.run_id = ? AND f.dataset_id = ?)" for _ in run_pairs) if run_pairs else "0") + " GROUP BY f.dataset_id, f.row_id")
    flag_params: List[Any] = [x for d, r in run_pairs for x in (r, d)]
    if flagged is True:
        where.append("fl.fids IS NOT NULL")
    elif flagged is False:
        where.append("fl.fids IS NULL")
    if severity:
        where.append("fl.sevs LIKE ?")
        params.append(f"%{severity.upper()}%")
    if finding_id:
        where.append("('|' || fl.fids || '|') LIKE ?")
        params.append(f"%|{finding_id}|%")
    base = f"FROM transactions t LEFT JOIN ({flag_join}) fl ON fl.dataset_id = t.dataset_id AND fl.row_id = t.row_id WHERE {' AND '.join(where)}"
    order_sql = f"{SORTS.get(sort, 't.txn_date')} {'DESC' if order == 'desc' else 'ASC'}, t.row_id"
    with connect(settings) as conn:
        total_row = conn.execute(f"SELECT COUNT(*) AS n, SUM(CASE WHEN t.amount > 0 THEN t.amount ELSE 0 END) AS inflow, "
                                 f"SUM(CASE WHEN t.amount < 0 THEN -t.amount ELSE 0 END) AS outflow {base}", (*flag_params, *params)).fetchone()
        rows = conn.execute(f"SELECT t.dataset_id, t.row_id, t.source_row, t.txn_date, t.description, t.amount, t.currency, t.reference, t.account, "
                            f"t.counterparty, t.category, t.balance, t.status, t.duplicate_of, fl.fids, fl.sevs {base} ORDER BY {order_sql} LIMIT ? OFFSET ?",
                            (*flag_params, *params, limit, offset)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["findings"] = sorted(set((d.pop("fids") or "").split("|")) - {""})
        sevs = set((d.pop("sevs") or "").split("|")) - {""}
        d["severity"] = next((s for s in ("HIGH", "MEDIUM", "LOW") if s in sevs), None)
        out.append(d)
    return {"total": int(total_row["n"] or 0), "offset": offset, "limit": limit, "rows": out,
            "totals": {"inflow": round(total_row["inflow"] or 0, 2), "outflow": round(total_row["outflow"] or 0, 2)}}


@router.get("/audits/{audit_id}/transactions", summary="Transactions in this audit's dataset with their findings")
def audit_transactions(audit_id: str, user=Depends(get_current_user), settings: Settings = Depends(get_settings),
                       q: Optional[str] = Query(default=None, max_length=200), date_from: Optional[str] = None, date_to: Optional[str] = None,
                       min_amount: Optional[float] = Query(default=None, ge=0), max_amount: Optional[float] = Query(default=None, ge=0),
                       direction: Optional[str] = Query(default=None, pattern="^(in|out)$"), flagged: Optional[bool] = None,
                       severity: Optional[str] = Query(default=None, pattern="^(HIGH|MEDIUM|LOW|high|medium|low)$"), finding_id: Optional[str] = Query(default=None, max_length=120),
                       include_skipped: bool = False, sort: str = Query(default="date", pattern="^(date|amount|abs_amount|row)$"),
                       order: str = Query(default="asc", pattern="^(asc|desc)$"), offset: int = Query(default=0, ge=0),
                       limit: int = Query(default=50, ge=1, le=500)) -> Dict[str, Any]:
    audit = _audit(user, audit_id, settings)
    if not audit.get("dataset_id"):
        return {"total": 0, "offset": 0, "limit": limit, "rows": [], "totals": {"inflow": 0, "outflow": 0}}
    ensure_transactions(settings, audit["dataset_id"])
    run = store.latest_for_audit(settings, user["organization_id"], audit_id, completed_only=True)
    if run:
        ensure_flags(settings, run)
    return query_transactions(settings, user["organization_id"], dataset_ids=[audit["dataset_id"]], run_ids={audit["dataset_id"]: run["run_id"] if run else None},
                              q=q, date_from=date_from, date_to=date_to, min_amount=min_amount, max_amount=max_amount, direction=direction, flagged=flagged,
                              severity=severity, finding_id=finding_id, include_skipped=include_skipped, sort=sort, order=order, offset=offset, limit=limit)


@router.get("/audits/{audit_id}/transactions/{row_id}", summary="One transaction: source row, findings and related transactions")
def audit_transaction(audit_id: str, row_id: int, user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> Dict[str, Any]:
    import json
    audit = _audit(user, audit_id, settings)
    if not audit.get("dataset_id"):
        raise HTTPException(status_code=404, detail="Transaction not found.")
    with connect(settings) as conn:
        row = conn.execute("SELECT * FROM transactions WHERE organization_id = ? AND dataset_id = ? AND row_id = ?",
                           (user["organization_id"], audit["dataset_id"], row_id)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Transaction not found.")
    txn = dict(row)
    txn["raw"] = json.loads(txn.pop("raw_json") or "null")
    txn.pop("notes_json", None)
    run = store.latest_for_audit(settings, user["organization_id"], audit_id, completed_only=True)
    findings = []
    if run:
        for f in run["result"]["findings"]:
            if any(r.get("type") == "transaction" and int(r["row_id"]) == row_id for r in f["source_refs"]):
                findings.append({k: f[k] for k in ("finding_id", "title", "severity", "rule_id", "status")})
    from app.assistant.service import Context, _related
    ctx = Context(settings, user["organization_id"], user, None, audit=audit, run=run or {"dataset_id": audit["dataset_id"]})
    related = _related(ctx, [txn]) if run or audit.get("dataset_id") else []
    return {"transaction": txn, "findings": findings, "related": related[:15]}


# ---------------------------------------------------------------------------
# reconciliation and reports
# ---------------------------------------------------------------------------

@router.get("/audits/{audit_id}/reconciliation", summary="Invoices matched against this audit's payments")
def audit_reconciliation(audit_id: str, user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> Dict[str, Any]:
    audit = _audit(user, audit_id, settings)
    period = (audit["period_start"], audit["period_end"])
    if not any(period) and audit.get("dataset_id"):
        try:
            meta = dataset_store.load_dataset_meta(audit["dataset_id"], settings)
            p = meta.get("period") or {}
            period = (p.get("start"), p.get("end"))
        except Exception:  # noqa: BLE001
            pass
    if audit.get("dataset_id"):
        ensure_transactions(settings, audit["dataset_id"])
    return reconciliation.reconcile_audit(settings, user["organization_id"], audit.get("dataset_id"), period)


@router.post("/audits/{audit_id}/reports", status_code=status.HTTP_201_CREATED, summary="Generate (or reuse) a report from the stored result")
def create_report(audit_id: str, body: ReportCreate, response: Response, user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> Dict[str, Any]:
    _can_write(user, "report.export")
    audit = _audit(user, audit_id, settings)
    run = _completed_run(settings, user, audit_id, body.run_id)
    meta = {}
    try:
        meta = dataset_store.load_dataset_meta(run["dataset_id"], settings)
    except Exception:  # noqa: BLE001
        pass
    record = report.create_report(settings, organization_id=user["organization_id"], audit=audit, run=run, title=body.title,
                                  created_by=user.get("email"), import_summary=_import_summary(settings, user["organization_id"], meta.get("import_id")))
    if record["reused"]:
        response.status_code = status.HTTP_200_OK
    else:
        workspace.log_activity(settings, user["organization_id"], user.get("email"), "report", f"Generated report “{record['title']}”", "report", record["report_id"], audit_id)
    return record


# ---------------------------------------------------------------------------
# legacy dataset endpoints (kept for compatibility; each dataset gets an audit)
# ---------------------------------------------------------------------------

def _audit_for_dataset(settings: Settings, user: dict, meta: Dict[str, Any]) -> Dict[str, Any]:
    for a in workspace.list_audits(settings, user["organization_id"], include_archived=True):
        if a.get("dataset_id") == meta["dataset_id"]:
            return a
    return workspace.create_audit(settings, organization_id=user["organization_id"], name=f"Audit — {meta['original_filename']}",
                                  period_start=None, period_end=None, dataset_id=meta["dataset_id"], config=None, created_by=user.get("email"))


@router.post("/datasets/{dataset_id}/audits", summary="Run (or reuse) an audit of a dataset (legacy; prefer /audits/{id}/runs)")
def start_dataset_audit(dataset_id: str, body: AuditRequest, response: Response, request: Request,
                        user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> Dict[str, Any]:
    _can_write(user, "audit.run")
    meta = _dataset_meta(user, dataset_id, settings, request)
    audit = _audit_for_dataset(settings, user, meta)
    config = {"supporting_documents": body.supporting_documents, "policy_checks": body.policy_checks}
    if body.document_threshold:
        config["document_threshold"] = body.document_threshold
    audit = workspace.update_audit(settings, audit["audit_id"], user["organization_id"], config=config)
    ensure_transactions(settings, dataset_id)
    run, cache = get_jobs(settings).submit(organization_id=user["organization_id"], dataset_id=dataset_id, options=_audit_options(audit),
                                           requested_by=user.get("email"), regenerate=body.regenerate, audit_id=audit["audit_id"])
    response.status_code = status.HTTP_200_OK if run["status"] == "completed" else status.HTTP_202_ACCEPTED
    return {"run": run_summary(run), "cache": cache, "audit_id": audit["audit_id"]}
