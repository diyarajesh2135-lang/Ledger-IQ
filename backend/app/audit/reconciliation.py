"""Invoice ↔ transaction matching for an audit (deterministic, recomputed on request).

Statuses follow the reconciliation service: MATCHED (candidate accepted on all
signals), POSSIBLE_MATCH (candidate needs confirmation), MISMATCH (candidates
exist but none is supported), NO_MATCH (no candidate). None of these means the
invoice is *paid*: bank and ledger confirmation are not connected.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Dict, List, Optional

from app.audit.rules import CONFIG
from app.config import Settings
from app.db import connect
from app.models.invoice_schemas import InvoiceData
from app.services import invoice_store
from app.services.invoice_reconciliation_service import reconcile_invoice

STATUS_LABELS = {"MATCHED": "Matched", "POSSIBLE_MATCH": "Possible match", "MISMATCH": "Discrepancy", "NO_MATCH": "No payment found"}


def dataset_transactions(settings: Settings, organization_id: str, dataset_id: str, start: Optional[str] = None, end: Optional[str] = None) -> List[Dict[str, Any]]:
    sql = ("SELECT row_id, txn_date, description, amount, reference, counterparty FROM transactions "
           "WHERE organization_id = ? AND dataset_id = ? AND status = 'accepted'")
    params: List[Any] = [organization_id, dataset_id]
    if start:
        sql += " AND txn_date >= ?"
        params.append(start)
    if end:
        sql += " AND txn_date <= ?"
        params.append(end)
    with connect(settings) as conn:
        rows = conn.execute(sql + " ORDER BY row_id", params).fetchall()
    return [{"row_id": r["row_id"], "transaction_date": r["txn_date"], "description": r["description"], "amount": r["amount"],
             "reference_number": r["reference"], "counterparty": r["counterparty"]} for r in rows]


def reconcile_audit(settings: Settings, organization_id: str, dataset_id: Optional[str], period: tuple) -> Dict[str, Any]:
    invoices = [r for r in invoice_store.list_all(settings) if r.get("organization_id") == organization_id and r.get("extracted")]
    txns = dataset_transactions(settings, organization_id, dataset_id) if dataset_id else []
    start, end = period
    slack = timedelta(days=CONFIG["invoice_period_slack_days"])
    items, counts = [], {"MATCHED": 0, "POSSIBLE_MATCH": 0, "MISMATCH": 0, "NO_MATCH": 0, "outside_period": 0, "unreadable": 0}
    for record in invoices:
        try:
            invoice = InvoiceData(**record["extracted"])
        except Exception:  # noqa: BLE001 - malformed extraction is reported, not hidden
            counts["unreadable"] += 1
            items.append({"invoice_id": record.get("invoice_id"), "filename": record.get("filename"), "status": "UNREADABLE",
                          "label": "Could not be read", "in_period": None})
            continue
        in_period = None
        if invoice.invoice_date and (start or end):
            in_period = ((not start or invoice.invoice_date >= date.fromisoformat(start) - slack)
                         and (not end or invoice.invoice_date <= date.fromisoformat(end) + slack))
        base = {"invoice_id": invoice.invoice_id, "filename": record.get("filename"), "vendor": invoice.vendor,
                "invoice_number": invoice.invoice_number, "invoice_date": str(invoice.invoice_date) if invoice.invoice_date else None,
                "total_amount": invoice.total_amount, "currency": invoice.currency, "in_period": in_period,
                "validation": (record.get("validation") or {}).get("status"), "review_status": record.get("status"),
                "duplicate_status": (record.get("duplicate") or {}).get("status")}
        if in_period is False:
            counts["outside_period"] += 1
            items.append({**base, "status": "OUTSIDE_PERIOD", "label": "Outside the audit period"})
            continue
        if not dataset_id:
            items.append({**base, "status": "NO_DATASET", "label": "No transactions imported yet"})
            continue
        rec = reconcile_invoice(invoice, txns)
        counts[rec.status] = counts.get(rec.status, 0) + 1
        matched = rec.matched_transaction or {}
        items.append({**base, "status": rec.status, "label": STATUS_LABELS.get(rec.status, rec.status), "match_score": round(rec.match_score, 2),
                      "matched_row_id": int(matched["row_id"]) if matched.get("row_id") is not None else None,
                      "matched": {"date": matched.get("transaction_date"), "description": matched.get("description"), "amount": matched.get("amount")} if matched else None,
                      "discrepancies": [r.replace("_", " ").lower() for r in rec.mismatch_reasons],
                      "signals": [{"name": s.name, "score": round(s.score, 2), "detail": s.detail} for s in rec.signals]})
    order = {"MISMATCH": 0, "NO_MATCH": 1, "POSSIBLE_MATCH": 2, "MATCHED": 3}
    items.sort(key=lambda i: (order.get(i["status"], 9), -(i.get("total_amount") or 0)))
    return {"invoices": items, "counts": counts, "total": len(invoices),
            "note": "A match links an invoice to a candidate payment in this file. It is not proof that the invoice is paid; bank and ledger confirmation are not connected."}
