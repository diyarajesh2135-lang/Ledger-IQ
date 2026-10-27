"""Policy documents: extracted text, candidate approval rules and their review."""
from __future__ import annotations

import re
from typing import Any, Dict, List

from fastapi import APIRouter, Depends, HTTPException

from app.audit import policy_rules, workspace
from app.audit.models import PolicyRuleDecision, PolicyRuleRevision
from app.config import Settings, get_settings
from app.dependencies.security import get_current_user
from app.services import knowledge_base

router = APIRouter(tags=["Policies"])
WRITE_ROLES = ("ADMIN", "ACCOUNTANT", "CA_AUDITOR")


def _doc(user: dict, document_id: str, settings: Settings) -> Dict[str, Any]:
    doc = next((d for d in knowledge_base.organisation_documents(user["organization_id"], settings) if d["document_id"] == document_id), None)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    return doc


def _err(exc: workspace.WorkspaceError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=exc.message)


@router.get("/policies", summary="Policy documents with their extracted rules")
def list_policies(user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> Dict[str, Any]:
    org = user["organization_id"]
    docs = knowledge_base.organisation_documents(org, settings)
    rules = workspace.list_policy_rules(settings, org)
    known = {r["document_id"] for r in rules}
    for d in docs:  # documents uploaded before rule extraction existed
        if d["document_id"] not in known:
            policy_rules.extract_for_document(settings, org, d)
    rules = workspace.list_policy_rules(settings, org)
    out = []
    for d in sorted(docs, key=lambda d: d.get("uploaded_at", ""), reverse=True):
        mine = [r for r in rules if r["document_id"] == d["document_id"] and r["status"] != "superseded"]
        out.append({k: d.get(k) for k in ("document_id", "filename", "file_type", "file_size_bytes", "page_count", "chunk_count", "uploaded_at",
                                          "extraction_status", "extracted_character_count")}
                   | {"rules": {s: sum(1 for r in mine if r["status"] == s) for s in ("proposed", "approved", "rejected")}})
    return {"documents": out, "status": knowledge_base.ensure_current(settings)}


@router.get("/policies/{document_id}", summary="Extracted text and rules of one policy document")
def get_policy(document_id: str, user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> Dict[str, Any]:
    doc = _doc(user, document_id, settings)
    text = policy_rules.document_text(doc)
    sentences = [" ".join(s.split()) for s in re.split(r"(?<=[.;!?])\s+|\n+", text or "")]
    rules = workspace.list_policy_rules(settings, user["organization_id"], document_id)
    return {"document": {k: doc.get(k) for k in ("document_id", "filename", "file_type", "file_size_bytes", "page_count", "chunk_count", "uploaded_at",
                                                 "extraction_status", "extracted_character_count", "checksum_sha256")},
            "text": text, "sentences": [s for s in sentences if s], "rules": rules}


@router.post("/policies/{document_id}/extract", summary="Re-run rule extraction for a document (keeps existing decisions)")
def extract(document_id: str, user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> List[Dict[str, Any]]:
    if user.get("role") not in WRITE_ROLES:
        raise HTTPException(status_code=403, detail="Your role cannot change policy rules.")
    return policy_rules.extract_for_document(settings, user["organization_id"], _doc(user, document_id, settings))


@router.post("/policy-rules/{rule_id}/decision", summary="Approve, reject or reopen a proposed policy rule")
def decide(rule_id: str, body: PolicyRuleDecision, user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> Dict[str, Any]:
    if user.get("role") not in WRITE_ROLES:
        raise HTTPException(status_code=403, detail="Your role cannot change policy rules.")
    status_ = {"approve": "approved", "reject": "rejected", "reopen": "proposed"}[body.decision]
    try:
        rule = workspace.set_policy_rule_status(settings, user["organization_id"], rule_id, status_, user.get("email"), body.note)
    except workspace.WorkspaceError as exc:
        raise _err(exc) from exc
    workspace.log_activity(settings, user["organization_id"], user.get("email"), "policy_rule", f"Policy rule {rule_id} {status_} ({rule['document_name']})", "policy_rule", rule_id)
    return rule


@router.put("/policy-rules/{rule_id}", summary="Correct a rule's limits (creates a new approved version)")
def revise(rule_id: str, body: PolicyRuleRevision, user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> Dict[str, Any]:
    if user.get("role") not in WRITE_ROLES:
        raise HTTPException(status_code=403, detail="Your role cannot change policy rules.")
    try:
        rule = workspace.revise_policy_rule(settings, user["organization_id"], rule_id, lower=body.lower_amount, upper=body.upper_amount,
                                            requirement=body.requirement, actor=user.get("email"), note=body.note)
    except workspace.WorkspaceError as exc:
        raise _err(exc) from exc
    workspace.log_activity(settings, user["organization_id"], user.get("email"), "policy_rule", f"Policy rule {rule_id} revised as {rule['rule_id']}", "policy_rule", rule["rule_id"])
    return rule
