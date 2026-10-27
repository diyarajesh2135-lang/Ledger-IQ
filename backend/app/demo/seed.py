"""Demo workspace: a sample audit built through the same import, policy and run paths a user would take.

Everything created here is labelled as demo data (audit name, activity log, policy-rule notes) so it is
never mistaken for the organisation's own records. Calling it again returns the existing demo audit.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

from app.audit import workspace
from app.config import Settings
from app.core.exceptions import DuplicateDocumentError
from app.imports import service as imports
from app.services import knowledge_base

HERE = Path(__file__).parent
DEMO_AUDIT_NAME = "Demo — Acme Traders, April 2025"
DEMO_PERIOD = ("2025-04-01", "2025-04-30")
STATEMENT = HERE / "acme_bank_statement_apr2025.csv"
POLICY = HERE / "purchase_approval_policy_demo.txt"
DEMO_NOTE = "Approved automatically when demo data was loaded."


def find_demo_audit(settings: Settings, organization_id: str) -> Optional[Dict[str, Any]]:
    return next((a for a in workspace.list_audits(settings, organization_id) if a["name"] == DEMO_AUDIT_NAME), None)


def _policy_document(settings: Settings, organization_id: str, user_email: Optional[str]) -> Optional[str]:
    from app.api.routes.rag_documents import ingest_policy_document

    try:
        doc = ingest_policy_document(settings, org=organization_id, user_email=user_email, filename=POLICY.name, content=POLICY.read_bytes())
        return doc["document_id"]
    except DuplicateDocumentError as exc:  # already uploaded earlier: reuse it
        existing = (exc.details or {}).get("existing_document_id")
        if existing:
            return existing
        docs = knowledge_base.organisation_documents(organization_id, settings)
        return next((d["document_id"] for d in docs if d.get("filename") == POLICY.name), None)


def seed(settings: Settings, *, organization_id: str, user_email: Optional[str]) -> Dict[str, Any]:
    """Create (or return) the demo audit. Returns {audit_id, created, steps}."""
    existing = find_demo_audit(settings, organization_id)
    if existing and existing.get("dataset_id"):
        return {"audit_id": existing["audit_id"], "created": False, "steps": ["The demo audit already exists."]}

    steps = []
    audit = existing or workspace.create_audit(settings, organization_id=organization_id, name=DEMO_AUDIT_NAME,
                                               period_start=DEMO_PERIOD[0], period_end=DEMO_PERIOD[1], dataset_id=None,
                                               config={"fcas_check": True}, created_by=user_email)
    audit_id = audit["audit_id"]
    workspace.log_activity(settings, organization_id, user_email, "audit_created", f"Loaded demo data: “{DEMO_AUDIT_NAME}”", "audit", audit_id, audit_id)
    steps.append("Created the demo audit for April 2025.")

    # Import the sample statement through the staged import (suggested mapping, then validation, then commit).
    record = imports.create_import(settings, organization_id=organization_id, user_email=user_email, filename=STATEMENT.name,
                                   content=STATEMENT.read_bytes(), audit_id=audit_id)
    mapping = {k: v["column"] for k, v in (record.get("suggestion") or {}).items()}
    result = imports.validate(settings, imports.get_import(settings, record["import_id"], organization_id), mapping, {})
    if result.get("blocking"):
        raise imports.ImportError_("The demo statement could not be validated.", 500)
    committed = imports.commit(settings, imports.get_import(settings, record["import_id"], organization_id), user_email=user_email,
                               acknowledge_rejections=True)
    s = committed["summary"]
    workspace.log_activity(settings, organization_id, user_email, "import",
                           f"Imported {s['accepted_rows']} demo transactions" + (f" ({s['rejected_rows']} rejected)" if s["rejected_rows"] else ""),
                           "dataset", committed["dataset_id"], audit_id)
    steps.append(f"Imported {s['accepted_rows']} transactions from the sample statement ({s['rejected_rows']} rows rejected with reasons).")

    # Sample purchase policy: extract its approval bands and approve them so the policy check applies.
    document_id = _policy_document(settings, organization_id, user_email)
    approved = 0
    if document_id:
        for rule in workspace.list_policy_rules(settings, organization_id, document_id):
            if rule["status"] == "proposed":
                workspace.set_policy_rule_status(settings, organization_id, rule["rule_id"], "approved", user_email, DEMO_NOTE)
                approved += 1
        steps.append(f"Added the sample purchase policy and approved {approved} approval band(s) from it.")

    # Start the run; the workspace page follows its progress.
    from app.api.routes.workspace import _audit_options
    from app.audit.jobs import get_jobs

    imports.ensure_transactions(settings, committed["dataset_id"])
    fresh = workspace.get_audit(settings, audit_id, organization_id)
    run, _cache = get_jobs(settings).submit(organization_id=organization_id, dataset_id=fresh["dataset_id"],
                                            options=_audit_options(fresh),
                                            requested_by=user_email, audit_id=audit_id)
    workspace.touch_audit(settings, audit_id)
    steps.append("Started the audit run.")

    # CA tools: Tally export settings (only if not set yet) and a sample GST reconciliation.
    from app.gst import recon as gst_engine, store as gst_store
    from app.ledger import mapping as ledger

    if not ledger.get_settings_row(settings, organization_id)["company_name"]:
        ledger.save_settings(settings, organization_id, "Acme Traders Pvt Ltd (demo)", "HDFC Bank Current A/c")
    if not any(r["name"] == DEMO_AUDIT_NAME for r in gst_store.list_all(settings, organization_id)):
        books, b2b = HERE / "purchase_register_apr2025.csv", HERE / "gstr2b_apr2025.json"
        result = gst_engine.run(books.read_bytes(), books.name, b2b.read_bytes(), b2b.name, 1.0)
        gst_store.save(settings, organization_id=organization_id, name=DEMO_AUDIT_NAME, period="2025-04", books_filename=books.name,
                       gstr2b_filename=b2b.name, result=result, created_by=user_email)
        steps.append("Reconciled the sample purchase register with the sample GSTR-2B.")
    return {"audit_id": audit_id, "created": True, "run_id": run["run_id"], "steps": steps}
