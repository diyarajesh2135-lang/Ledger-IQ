"""Bookkeeping tools on an audit's transactions: ledger mapping, Tally export and MIS."""
from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.audit import workspace
from app.config import Settings, get_settings
from app.dependencies.security import get_current_user
from app.ledger import mapping, mis

router = APIRouter(tags=["Ledger mapping & MIS"])
WRITE_ROLES = ("ADMIN", "ACCOUNTANT", "CA_AUDITOR")


class LedgerChoice(BaseModel):
    ledger: Optional[str] = Field(default=None, max_length=80)
    group: Optional[str] = Field(default=None, max_length=40)
    rule_pattern: Optional[str] = Field(default=None, max_length=80, description="Also create a rule for descriptions containing this text")


class RuleCreate(BaseModel):
    pattern: str = Field(min_length=2, max_length=80)
    ledger: str = Field(min_length=1, max_length=80)
    group: str
    direction: Literal["any", "in", "out"] = "any"


class LedgerSettingsBody(BaseModel):
    company_name: str = Field(default="", max_length=120)
    bank_ledger: str = Field(default="", max_length=80)


def _guard(user: dict) -> None:
    if user.get("role") not in WRITE_ROLES:
        raise HTTPException(status_code=403, detail="Your role cannot change ledger mapping.")


def _err(exc: mapping.LedgerError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=exc.message)


def _audit(settings: Settings, user: dict, audit_id: str) -> Dict[str, Any]:
    try:
        audit = workspace.get_audit(settings, audit_id, user["organization_id"])
    except workspace.WorkspaceError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message) from exc
    if not audit.get("dataset_id"):
        raise HTTPException(status_code=409, detail="Import transactions into this audit first.")
    return audit


def _rows(settings: Settings, user: dict, audit: Dict[str, Any]) -> List[Dict[str, Any]]:
    return mapping.mapped_rows(settings, user["organization_id"], audit["dataset_id"], (audit.get("period_start"), audit.get("period_end")))


@router.get("/audits/{audit_id}/ledgers", summary="Every transaction with its suggested or chosen Tally ledger")
def ledgers(audit_id: str, user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> Dict[str, Any]:
    audit = _audit(settings, user, audit_id)
    rows = _rows(settings, user, audit)
    return {"rows": rows, "summary": mapping.summary(rows), "settings": mapping.get_settings_row(settings, user["organization_id"]),
            "rules": mapping.list_rules(settings, user["organization_id"]), "groups": mapping.GROUPS,
            "known_ledgers": sorted({(r["ledger"], r["group"]) for r in rows} | {(b[1], b[2]) for b in mapping.BUILTIN})}


@router.put("/audits/{audit_id}/ledgers/{row_id}", summary="Choose the ledger for one transaction (empty ledger clears the choice)")
def choose(audit_id: str, row_id: int, body: LedgerChoice, user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> Dict[str, Any]:
    _guard(user)
    audit = _audit(settings, user, audit_id)
    org = user["organization_id"]
    try:
        mapping.set_override(settings, org, audit["dataset_id"], row_id, body.ledger, body.group, user.get("email"))
        rule = None
        if body.rule_pattern and body.ledger:
            rule = mapping.add_rule(settings, org, body.rule_pattern, body.ledger, body.group or "", "any", user.get("email"))
    except mapping.LedgerError as exc:
        raise _err(exc) from exc
    workspace.log_activity(settings, org, user.get("email"), "ledger", f"Row T{row_id} mapped to {body.ledger or 'its suggestion'}"
                           + (f"; new rule “{rule['pattern']}” → {rule['ledger']}" if rule else ""), "transaction", str(row_id), audit_id)
    return ledgers(audit_id, user, settings)


@router.get("/ledger-rules", summary="Your organisation's ledger rules")
def rules(user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> List[Dict[str, Any]]:
    return mapping.list_rules(settings, user["organization_id"])


@router.post("/ledger-rules", status_code=status.HTTP_201_CREATED, summary="Add a rule: descriptions containing text → ledger")
def add_rule(body: RuleCreate, user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> Dict[str, Any]:
    _guard(user)
    try:
        return mapping.add_rule(settings, user["organization_id"], body.pattern, body.ledger, body.group, body.direction, user.get("email"))
    except mapping.LedgerError as exc:
        raise _err(exc) from exc


@router.delete("/ledger-rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None, summary="Delete a ledger rule")
def delete_rule(rule_id: str, user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> None:
    _guard(user)
    try:
        mapping.delete_rule(settings, user["organization_id"], rule_id)
    except mapping.LedgerError as exc:
        raise _err(exc) from exc


@router.put("/ledger-settings", summary="Tally company name and bank ledger used in exports")
def put_settings(body: LedgerSettingsBody, user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> Dict[str, Any]:
    _guard(user)
    return mapping.save_settings(settings, user["organization_id"], body.company_name, body.bank_ledger)


@router.get("/audits/{audit_id}/tally", summary="Download Tally XML: kind=masters (ledgers, import first) or kind=vouchers; or kind=csv")
def tally(audit_id: str, kind: Literal["masters", "vouchers", "csv"] = "vouchers", user=Depends(get_current_user),
          settings: Settings = Depends(get_settings)) -> Response:
    audit = _audit(settings, user, audit_id)
    rows = _rows(settings, user, audit)
    cfg = mapping.get_settings_row(settings, user["organization_id"])
    slug = "".join(c if c.isalnum() else "-" for c in audit["name"]).strip("-")[:40] or "audit"
    if kind == "csv":
        return Response("﻿" + mapping.rows_csv(rows, cfg["bank_ledger"]), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{slug}-ledger-mapping.csv"'})
    if kind == "masters":
        body = mapping.masters_xml(rows, cfg["company_name"], cfg["bank_ledger"])
    else:
        body, n = mapping.vouchers_xml(rows, cfg["company_name"], cfg["bank_ledger"])
        workspace.log_activity(settings, user["organization_id"], user.get("email"), "tally_export", f"Exported {n} vouchers to Tally XML", "audit", audit_id, audit_id)
    return Response(body, media_type="application/xml", headers={"Content-Disposition": f'attachment; filename="{slug}-tally-{kind}.xml"'})


@router.get("/audits/{audit_id}/mis", summary="MIS: monthly cash flow, balance trend, spend by ledger, top customers and vendors")
def mis_view(audit_id: str, user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> Dict[str, Any]:
    audit = _audit(settings, user, audit_id)
    return mis.build(settings, user["organization_id"], audit["dataset_id"], (audit.get("period_start"), audit.get("period_end")))
