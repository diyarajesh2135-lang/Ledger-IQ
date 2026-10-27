"""Saved GST reconciliations (organisation-scoped) and their CSV exports."""
from __future__ import annotations

import csv
import io
import json
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.config import Settings
from app.db import connect, transaction
from app.gst.recon import HEADS, GSTError

STATUS_LABELS = {"matched": "Matched", "mismatch": "Mismatch", "probable": "Probable match", "books_only": "Not in GSTR-2B", "gstr2b_only": "Not in books"}


def save(settings: Settings, *, organization_id: str, name: str, period: Optional[str], books_filename: str, gstr2b_filename: str,
         result: Dict[str, Any], created_by: Optional[str]) -> Dict[str, Any]:
    recon_id = uuid.uuid4().hex[:16]
    row = {"recon_id": recon_id, "organization_id": organization_id, "name": name, "period": period, "books_filename": books_filename,
           "gstr2b_filename": gstr2b_filename, "options_json": json.dumps(result["inputs"]), "summary_json": json.dumps(result["summary"]),
           "result_json": json.dumps(result, default=str), "created_by": created_by, "created_at": datetime.now(timezone.utc).isoformat()}
    with transaction(settings) as conn:
        conn.execute(f"INSERT INTO gst_reconciliations ({', '.join(row)}) VALUES ({', '.join('?' for _ in row)})", tuple(row.values()))
    return get(settings, organization_id, recon_id)


def _public(r, full: bool) -> Dict[str, Any]:
    out = {"recon_id": r["recon_id"], "name": r["name"], "period": r["period"], "books_filename": r["books_filename"],
           "gstr2b_filename": r["gstr2b_filename"], "created_by": r["created_by"], "created_at": r["created_at"], "summary": json.loads(r["summary_json"])}
    if full:
        out.update(json.loads(r["result_json"]))
    return out


def list_all(settings: Settings, organization_id: str) -> List[Dict[str, Any]]:
    with connect(settings) as conn:
        rows = conn.execute("SELECT * FROM gst_reconciliations WHERE organization_id = ? ORDER BY created_at DESC", (organization_id,)).fetchall()
    return [_public(r, False) for r in rows]


def get(settings: Settings, organization_id: str, recon_id: str) -> Dict[str, Any]:
    with connect(settings) as conn:
        r = conn.execute("SELECT * FROM gst_reconciliations WHERE recon_id = ? AND organization_id = ?", (recon_id, organization_id)).fetchone()
    if r is None:
        raise GSTError("Reconciliation not found.", 404)
    return _public(r, True)


def delete(settings: Settings, organization_id: str, recon_id: str) -> None:
    get(settings, organization_id, recon_id)
    with transaction(settings) as conn:
        conn.execute("DELETE FROM gst_reconciliations WHERE recon_id = ? AND organization_id = ?", (recon_id, organization_id))


def rows_csv(recon: Dict[str, Any]) -> str:
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Status", "Supplier GSTIN", "Supplier", "Invoice no (books)", "Invoice no (GSTR-2B)", "Date (books)", "Date (GSTR-2B)",
                "Taxable (books)", "Taxable (GSTR-2B)"] + [f"{h.upper()} (books)" for h in HEADS] + [f"{h.upper()} (GSTR-2B)" for h in HEADS]
               + ["Tax (books)", "Tax (GSTR-2B)", "ITC available per GSTR-2B", "Reasons", "Notes"])
    for r in recon["rows"]:
        b, g = r["books"] or {}, r["gstr2b"] or {}
        w.writerow([STATUS_LABELS[r["status"]], r["gstin"], r["supplier"], b.get("invoice_no", ""), g.get("invoice_no", ""), b.get("date", ""), g.get("date", ""),
                    b.get("taxable", ""), g.get("taxable", "")] + [b.get(h, "") for h in HEADS] + [g.get(h, "") for h in HEADS]
                   + [b.get("tax", ""), g.get("tax", ""), "" if not g else ("Yes" if g.get("itc_available") is not False else "No"),
                      " ".join(r["reasons"]), " ".join(r["notes"])])
    return out.getvalue()


def followups_csv(recon: Dict[str, Any]) -> str:
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Supplier GSTIN", "Supplier", "Invoices to follow up", "Tax at stake (₹)", "Ask the supplier to"])
    for v in recon["summary"]["vendor_followups"]:
        w.writerow([v["gstin"], v["supplier"], "; ".join(v["invoices"]), f"{v['tax_at_stake']:.2f}", "File or correct these invoices in GSTR-1/IFF so they appear in our GSTR-2B."])
    return out.getvalue()
