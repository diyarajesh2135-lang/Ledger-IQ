"""Ledger mapping for bank transactions and Tally XML export.

Each transaction gets a Tally ledger by, in order:
  1. a manual choice saved for that row,
  2. the organisation's own rules (keyword → ledger), newest first,
  3. built-in rules for common Indian SME expenses,
  4. a party ledger read from the description ("Payment to X" → X under Sundry Creditors),
  5. otherwise "Suspense A/c" so nothing is silently guessed.
The source of every choice is returned so the accountant can see why.

The Tally export follows Tally's XML import format (ENVELOPE / IMPORTDATA / TALLYMESSAGE). It has been
checked for structure here, not imported into a live Tally installation.
"""
from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from xml.sax.saxutils import escape, quoteattr

from app.config import Settings
from app.db import connect, transaction

SUSPENSE = ("Suspense A/c", "Suspense A/c")
DEFAULT_BANK = "Bank A/c"

# (pattern, ledger, group, direction)
BUILTIN: List[Tuple[str, str, str, str]] = [
    (r"\brent\b", "Rent", "Indirect Expenses", "out"),
    (r"salar|wages|payroll|stipend", "Salaries & Wages", "Indirect Expenses", "out"),
    (r"bank charges|sms charges|service charge|annual fee|processing fee|chq book|cheque book", "Bank Charges", "Indirect Expenses", "out"),
    (r"internet|broadband|telephone|mobile bill|airtel|\bjio\b|vodafone|\bvi\b", "Telephone & Internet", "Indirect Expenses", "out"),
    (r"software|subscription|saas|\baws\b|google workspace|microsoft|zoho|adobe", "Software Subscriptions", "Indirect Expenses", "out"),
    (r"courier|postage|shipping|dtdc|blue ?dart|delhivery", "Courier & Postage", "Indirect Expenses", "out"),
    (r"office supplies|stationery|printing", "Printing & Stationery", "Indirect Expenses", "out"),
    (r"travel|flight|airline|railway|irctc|hotel|\buber\b|\bola\b|\bcab\b", "Travelling Expenses", "Indirect Expenses", "out"),
    (r"electricity|power bill|msedcl|bescom|tata power|adani electricity", "Electricity Charges", "Indirect Expenses", "out"),
    (r"consult|professional fee|legal fee|audit fee|retainer", "Professional Fees", "Indirect Expenses", "out"),
    (r"equipment|computer|laptop|machinery|furniture|printer", "Office Equipment", "Fixed Assets", "out"),
    (r"\bgst\b|cgst|sgst|igst|gst payment|challan", "GST Payable", "Duties & Taxes", "out"),
    (r"\btds\b", "TDS Payable", "Duties & Taxes", "out"),
    (r"insurance|premium", "Insurance", "Indirect Expenses", "out"),
    (r"interest", "Interest Paid", "Indirect Expenses", "out"),
    (r"interest", "Interest Received", "Indirect Incomes", "in"),
    (r"transfer from savings|own transfer|self transfer|from savings", "Savings Bank A/c", "Bank Accounts", "any"),
    (r"refund", "Suspense A/c", "Suspense A/c", "in"),
]
_PARTY = [
    (re.compile(r"^(?:payment to|paid to|neft to|imps to|upi to|transfer to)\s+(.+)$", re.I), "Sundry Creditors", "out"),
    (re.compile(r"^(?:client receipt|receipt from|received from|payment from|neft from|imps from|upi from)\s*[-:]?\s*(.+)$", re.I), "Sundry Debtors", "in"),
    (re.compile(r"^.+?\s-\s(.+)$"), None, "any"),  # "Equipment purchase - Delta Computers" (only used when nothing else matched)
]
GROUPS = ["Indirect Expenses", "Direct Expenses", "Indirect Incomes", "Direct Incomes", "Sales Accounts", "Purchase Accounts", "Fixed Assets",
          "Sundry Creditors", "Sundry Debtors", "Duties & Taxes", "Bank Accounts", "Cash-in-Hand", "Loans (Liability)", "Capital Account",
          "Current Assets", "Current Liabilities", "Suspense A/c"]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class LedgerError(Exception):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.message, self.status = message, status


def _clean_party(name: str) -> str:
    name = re.sub(r"\b(utr|ref|neft|imps|upi)\b.*$", "", name, flags=re.I)
    return re.sub(r"\s{2,}", " ", name).strip(" -:/.")[:60]


# ---------------------------------------------------------------------------
# settings and rules
# ---------------------------------------------------------------------------

def get_settings_row(settings: Settings, org: str) -> Dict[str, Any]:
    with connect(settings) as conn:
        r = conn.execute("SELECT company_name, bank_ledger FROM ledger_settings WHERE organization_id = ?", (org,)).fetchone()
    return {"company_name": (r and r["company_name"]) or "", "bank_ledger": (r and r["bank_ledger"]) or DEFAULT_BANK}


def save_settings(settings: Settings, org: str, company_name: str, bank_ledger: str) -> Dict[str, Any]:
    bank_ledger = bank_ledger.strip()[:80] or DEFAULT_BANK
    with transaction(settings) as conn:
        conn.execute("INSERT INTO ledger_settings (organization_id, company_name, bank_ledger, updated_at) VALUES (?,?,?,?) "
                     "ON CONFLICT(organization_id) DO UPDATE SET company_name = excluded.company_name, bank_ledger = excluded.bank_ledger, updated_at = excluded.updated_at",
                     (org, company_name.strip()[:120], bank_ledger, _now()))
    return get_settings_row(settings, org)


def list_rules(settings: Settings, org: str) -> List[Dict[str, Any]]:
    with connect(settings) as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM ledger_rules WHERE organization_id = ? ORDER BY created_at DESC", (org,)).fetchall()]


def add_rule(settings: Settings, org: str, pattern: str, ledger: str, group: str, direction: str, actor: Optional[str]) -> Dict[str, Any]:
    pattern, ledger = pattern.strip(), ledger.strip()
    if len(pattern) < 2:
        raise LedgerError("Enter at least two characters of text to match.")
    if not ledger:
        raise LedgerError("Choose a ledger.")
    if group not in GROUPS:
        raise LedgerError("Choose a Tally group from the list.")
    if direction not in ("any", "in", "out"):
        raise LedgerError("Direction must be any, in or out.")
    rule = {"rule_id": uuid.uuid4().hex[:12], "organization_id": org, "pattern": pattern[:80], "ledger": ledger[:80], "ledger_group": group,
            "direction": direction, "created_by": actor, "created_at": _now()}
    with transaction(settings) as conn:
        conn.execute(f"INSERT INTO ledger_rules ({', '.join(rule)}) VALUES ({', '.join('?' for _ in rule)})", tuple(rule.values()))
    return rule


def delete_rule(settings: Settings, org: str, rule_id: str) -> None:
    with transaction(settings) as conn:
        if conn.execute("DELETE FROM ledger_rules WHERE rule_id = ? AND organization_id = ?", (rule_id, org)).rowcount == 0:
            raise LedgerError("Rule not found.", 404)


def set_override(settings: Settings, org: str, dataset_id: str, row_id: int, ledger: Optional[str], group: Optional[str], actor: Optional[str]) -> None:
    with transaction(settings) as conn:
        if not ledger:
            conn.execute("DELETE FROM ledger_overrides WHERE organization_id = ? AND dataset_id = ? AND row_id = ?", (org, dataset_id, row_id))
            return
        if group not in GROUPS:
            raise LedgerError("Choose a Tally group from the list.")
        conn.execute("INSERT INTO ledger_overrides (organization_id, dataset_id, row_id, ledger, ledger_group, updated_by, updated_at) VALUES (?,?,?,?,?,?,?) "
                     "ON CONFLICT(organization_id, dataset_id, row_id) DO UPDATE SET ledger = excluded.ledger, ledger_group = excluded.ledger_group, "
                     "updated_by = excluded.updated_by, updated_at = excluded.updated_at",
                     (org, dataset_id, row_id, ledger.strip()[:80], group, actor, _now()))


# ---------------------------------------------------------------------------
# mapping
# ---------------------------------------------------------------------------

def _direction_ok(rule_dir: str, amount: float) -> bool:
    return rule_dir == "any" or (rule_dir == "out") == (amount < 0)


def suggest(description: str, amount: float, rules: List[Dict[str, Any]]) -> Dict[str, Any]:
    text = (description or "").strip()
    low = text.lower()
    for r in rules:
        if r["pattern"].lower() in low and _direction_ok(r["direction"], amount):
            return {"ledger": r["ledger"], "group": r["ledger_group"], "source": "your_rule", "why": f"Your rule: contains “{r['pattern']}”", "rule_id": r["rule_id"]}
    for pattern, ledger, group, direction in BUILTIN:
        if re.search(pattern, low) and _direction_ok(direction, amount):
            return {"ledger": ledger, "group": group, "source": "builtin", "why": f"Built-in rule for {ledger.lower()}"}
    for rx, group, direction in _PARTY:
        m = rx.match(text)
        if m and _direction_ok(direction, amount):
            party = _clean_party(m.group(1))
            if party:
                group = group or ("Sundry Creditors" if amount < 0 else "Sundry Debtors")
                return {"ledger": party, "group": group, "source": "party", "why": f"Party name read from the description ({'creditor' if group == 'Sundry Creditors' else 'debtor'})"}
    return {"ledger": SUSPENSE[0], "group": SUSPENSE[1], "source": "unmapped", "why": "No rule matched — choose a ledger"}


def mapped_rows(settings: Settings, org: str, dataset_id: str, period: Tuple[Optional[str], Optional[str]] = (None, None)) -> List[Dict[str, Any]]:
    rules = list_rules(settings, org)
    with connect(settings) as conn:
        txns = conn.execute("SELECT row_id, txn_date, description, amount, reference, balance, status FROM transactions "
                            "WHERE organization_id = ? AND dataset_id = ? ORDER BY txn_date, row_id", (org, dataset_id)).fetchall()
        overrides = {r["row_id"]: r for r in conn.execute("SELECT * FROM ledger_overrides WHERE organization_id = ? AND dataset_id = ?", (org, dataset_id)).fetchall()}
    start, end = period
    out = []
    for t in txns:
        amount = float(t["amount"] or 0)
        o = overrides.get(t["row_id"])
        m = ({"ledger": o["ledger"], "group": o["ledger_group"], "source": "manual", "why": f"Set by {o['updated_by'] or 'a reviewer'}"} if o
             else suggest(t["description"], amount, rules))
        in_period = not ((start and t["txn_date"] and t["txn_date"] < start) or (end and t["txn_date"] and t["txn_date"] > end))
        out.append({"row_id": t["row_id"], "date": t["txn_date"], "description": t["description"], "reference": t["reference"], "amount": amount,
                    "status": t["status"], "in_period": in_period, **m})
    return out


def summary(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    by: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for r in rows:
        if not r["in_period"]:
            continue
        k = (r["ledger"], r["group"])
        e = by.setdefault(k, {"ledger": r["ledger"], "group": r["group"], "count": 0, "debit": 0.0, "credit": 0.0})
        e["count"] += 1
        if r["amount"] < 0:
            e["debit"] += -r["amount"]
        else:
            e["credit"] += r["amount"]
    counts = {s: sum(1 for r in rows if r["source"] == s and r["in_period"]) for s in ("manual", "your_rule", "builtin", "party", "unmapped")}
    return {"ledgers": sorted(by.values(), key=lambda e: -(e["debit"] + e["credit"])), "counts": counts,
            "in_period": sum(1 for r in rows if r["in_period"]), "outside_period": sum(1 for r in rows if not r["in_period"])}


# ---------------------------------------------------------------------------
# Tally XML
# ---------------------------------------------------------------------------

def _envelope(report: str, company: str, body: str) -> str:
    company_xml = f"<STATICVARIABLES><SVCURRENTCOMPANY>{escape(company)}</SVCURRENTCOMPANY></STATICVARIABLES>" if company else ""
    return ("<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<ENVELOPE>\n <HEADER><TALLYREQUEST>Import Data</TALLYREQUEST></HEADER>\n <BODY>\n  <IMPORTDATA>\n"
            f"   <REQUESTDESC><REPORTNAME>{report}</REPORTNAME>{company_xml}</REQUESTDESC>\n   <REQUESTDATA>\n{body}   </REQUESTDATA>\n  </IMPORTDATA>\n </BODY>\n</ENVELOPE>\n")


def masters_xml(rows: List[Dict[str, Any]], company: str, bank_ledger: str) -> str:
    ledgers = {(bank_ledger, "Bank Accounts")}
    ledgers |= {(r["ledger"], r["group"]) for r in rows if r["in_period"]}
    parts = []
    for name, group in sorted(ledgers):
        parts.append(f"    <TALLYMESSAGE xmlns:UDF=\"TallyUDF\">\n     <LEDGER NAME={quoteattr(name)} ACTION=\"Create\">\n"
                     f"      <NAME.LIST><NAME>{escape(name)}</NAME></NAME.LIST>\n      <PARENT>{escape(group)}</PARENT>\n"
                     "     </LEDGER>\n    </TALLYMESSAGE>\n")
    return _envelope("All Masters", company, "".join(parts))


def vouchers_xml(rows: List[Dict[str, Any]], company: str, bank_ledger: str) -> Tuple[str, int]:
    parts, n = [], 0
    for r in rows:
        if not r["in_period"] or not r["amount"] or not r["date"]:
            continue
        n += 1
        amt = abs(r["amount"])
        contra = r["group"] in ("Bank Accounts", "Cash-in-Hand")
        vtype = "Contra" if contra else ("Payment" if r["amount"] < 0 else "Receipt")
        # Tally convention: debit lines are negative amounts with ISDEEMEDPOSITIVE=Yes.
        dr, cr = (r["ledger"], bank_ledger) if r["amount"] < 0 else (bank_ledger, r["ledger"])
        narration = (r["description"] or "") + (f" (Ref {r['reference']})" if r.get("reference") else "")
        parts.append(
            f"    <TALLYMESSAGE xmlns:UDF=\"TallyUDF\">\n     <VOUCHER VCHTYPE=\"{vtype}\" ACTION=\"Create\">\n"
            f"      <DATE>{r['date'].replace('-', '')}</DATE>\n      <VOUCHERTYPENAME>{vtype}</VOUCHERTYPENAME>\n"
            f"      <VOUCHERNUMBER>LIQ-{r['row_id']}</VOUCHERNUMBER>\n      <NARRATION>{escape(narration)}</NARRATION>\n"
            f"      <ALLLEDGERENTRIES.LIST><LEDGERNAME>{escape(dr)}</LEDGERNAME><ISDEEMEDPOSITIVE>Yes</ISDEEMEDPOSITIVE><AMOUNT>-{amt:.2f}</AMOUNT></ALLLEDGERENTRIES.LIST>\n"
            f"      <ALLLEDGERENTRIES.LIST><LEDGERNAME>{escape(cr)}</LEDGERNAME><ISDEEMEDPOSITIVE>No</ISDEEMEDPOSITIVE><AMOUNT>{amt:.2f}</AMOUNT></ALLLEDGERENTRIES.LIST>\n"
            "     </VOUCHER>\n    </TALLYMESSAGE>\n")
    return _envelope("Vouchers", company, "".join(parts)), n


def rows_csv(rows: List[Dict[str, Any]], bank_ledger: str) -> str:
    import csv
    import io
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Row", "Date", "Description", "Reference", "Amount", "Voucher type", "Debit ledger", "Credit ledger", "Ledger group", "Mapped by", "In audit period"])
    for r in rows:
        contra = r["group"] in ("Bank Accounts", "Cash-in-Hand")
        vtype = "Contra" if contra else ("Payment" if r["amount"] < 0 else "Receipt")
        dr, cr = (r["ledger"], bank_ledger) if r["amount"] < 0 else (bank_ledger, r["ledger"])
        w.writerow([r["row_id"], r["date"], r["description"], r["reference"] or "", f"{r['amount']:.2f}", vtype, dr, cr, r["group"], r["why"], "Yes" if r["in_period"] else "No"])
    return out.getvalue()
