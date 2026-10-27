"""Canonical transaction fields, header synonyms, value parsers and mapping suggestions."""
from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Dict, List, Optional, Tuple

FIELDS: List[Dict[str, str]] = [
    {"key": "date", "label": "Transaction date", "help": "Date the transaction was posted or made. Required."},
    {"key": "description", "label": "Description", "help": "Narration, particulars or memo."},
    {"key": "amount", "label": "Amount (single column)", "help": "One signed amount column. Use instead of Debit/Credit."},
    {"key": "debit", "label": "Debit / withdrawal", "help": "Money out. Use with Credit instead of Amount."},
    {"key": "credit", "label": "Credit / deposit", "help": "Money in. Use with Debit instead of Amount."},
    {"key": "direction", "label": "Dr/Cr indicator", "help": "Column saying whether the amount is a debit or credit."},
    {"key": "currency", "label": "Currency", "help": "ISO code such as INR. Optional."},
    {"key": "reference", "label": "Reference", "help": "Cheque, UTR or transaction reference."},
    {"key": "account", "label": "Account", "help": "Account name or number."},
    {"key": "counterparty", "label": "Counterparty", "help": "Payee or payer, if a separate column exists."},
    {"key": "category", "label": "Category", "help": "Category from your accounting tool, if any."},
    {"key": "balance", "label": "Running balance", "help": "Balance after the transaction. Enables the balance arithmetic check."},
]
FIELD_KEYS = [f["key"] for f in FIELDS]

SYNONYMS: Dict[str, List[str]] = {
    "date": ["date", "txn_date", "transaction_date", "tran_date", "value_dt", "txn_dt", "tran_dt", "trans_dt", "posting_dt", "posting_date", "post_date", "trans_date", "booking_date",
             "value_date", "date_of_transaction", "entry_date", "voucher_date"],
    "description": ["description", "narration", "particulars", "details", "remarks", "transaction_details", "memo",
                    "transaction_description", "narrative", "transaction_remarks"],
    "amount": ["amount", "txn_amount", "transaction_amount", "amount_inr", "amt", "net_amount", "value"],
    "debit": ["debit", "withdrawal_amt", "withdrawal", "withdrawals", "debit_amount", "dr_amount", "debit_amt", "money_out", "paid_out", "dr"],
    "credit": ["credit", "deposit_amt", "deposit", "deposits", "credit_amount", "cr_amount", "credit_amt", "money_in", "paid_in", "cr"],
    "direction": ["type", "transaction_type", "dr_cr", "cr_dr", "dr_cr_indicator", "cr_dr_indicator", "debit_credit", "txn_type"],
    "currency": ["currency", "ccy", "currency_code", "cur"],
    "reference": ["reference", "reference_number", "ref_no", "ref", "chq_ref_no", "cheque_no", "chq_no", "utr", "utr_no",
                  "transaction_id", "txn_id", "reference_no", "voucher_no", "instrument_no"],
    "account": ["account", "account_number", "account_no", "acct_no", "account_name", "ledger", "ledger_account"],
    "counterparty": ["counterparty", "payee", "payer", "vendor", "beneficiary", "party", "party_name", "customer", "supplier", "merchant"],
    "category": ["category", "transaction_category", "expense_category", "head", "expense_head", "account_head"],
    "balance": ["balance", "closing_balance", "running_balance", "available_balance", "balance_amt", "bal"],
}

DATE_FORMATS: List[Tuple[str, str]] = [
    ("%Y-%m-%d", "YYYY-MM-DD"), ("%d/%m/%Y", "DD/MM/YYYY"), ("%m/%d/%Y", "MM/DD/YYYY"), ("%d-%m-%Y", "DD-MM-YYYY"),
    ("%d.%m.%Y", "DD.MM.YYYY"), ("%d/%m/%y", "DD/MM/YY"), ("%d-%m-%y", "DD-MM-YY"), ("%d-%b-%Y", "DD-Mon-YYYY"),
    ("%d %b %Y", "DD Mon YYYY"), ("%d-%b-%y", "DD-Mon-YY"), ("%d %B %Y", "DD Month YYYY"), ("%b %d, %Y", "Mon DD, YYYY"),
    ("%Y/%m/%d", "YYYY/MM/DD"), ("%m-%d-%Y", "MM-DD-YYYY"),
]
DATE_FORMAT_LABELS = dict(DATE_FORMATS)
_TIME_SUFFIX = re.compile(r"[ T]\d{1,2}:\d{2}(:\d{2})?(\.\d+)?( ?[AaPp][Mm])?$")

CURRENCY_SYMBOLS = {"₹": "INR", "RS": "INR", "RS.": "INR", "$": "USD", "US$": "USD", "€": "EUR", "£": "GBP"}


def normalise_header(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(name).strip().lower()).strip("_")


# ---------------------------------------------------------------------------
# value parsers
# ---------------------------------------------------------------------------

def parse_date(value: str, fmt: str) -> Optional[date]:
    text = _TIME_SUFFIX.sub("", (value or "").strip())
    if not text:
        return None
    try:
        return datetime.strptime(text, fmt).date()
    except ValueError:
        return None


def detect_date_format(values: List[str]) -> Tuple[Optional[str], bool]:
    """Best format for the sample and whether DD/MM vs MM/DD remains ambiguous."""
    sample = [v for v in values if v and v.strip()][:500]
    if not sample:
        return None, False
    scores = []
    for fmt, _ in DATE_FORMATS:
        ok = sum(1 for v in sample if parse_date(v, fmt) is not None)
        if ok:
            scores.append((ok, fmt))
    if not scores:
        return None, False
    scores.sort(key=lambda s: (-s[0], [f for f, _ in DATE_FORMATS].index(s[1])))
    best_count, best = scores[0]
    pairs = {"%d/%m/%Y": "%m/%d/%Y", "%m/%d/%Y": "%d/%m/%Y", "%d-%m-%Y": "%m-%d-%Y", "%m-%d-%Y": "%d-%m-%Y"}
    rival = pairs.get(best)
    ambiguous = bool(rival and any(c == best_count and f == rival for c, f in scores))
    if ambiguous and best.startswith("%m"):
        best = rival  # Indian convention: prefer day first when both read every value
    return best, ambiguous


_AMOUNT_CLEAN = re.compile(r"[^\d.,\-]")
_CCY_AFFIX = re.compile(r"^\s*(₹|rs\.?|inr|us\$|\$|usd|€|eur|£|gbp)\s*|\s*(₹|rs\.?|inr|usd|eur|gbp)\s*$", re.I)


def parse_amount(value: str, decimal_mark: str = ".") -> Tuple[Optional[Decimal], Optional[str]]:
    """Parse '₹1,23,456.50', '(500.00)', '1,200.00 Dr', '-45', '1.234,56' (decimal ','). Returns (value, sign_hint)."""
    text = (value or "").strip()
    if not text or text in ("-", "--", "—"):
        return None, None
    hint = None
    upper = text.upper()
    for suffix, sign in ((" DR", "dr"), (" CR", "cr"), ("DR", "dr"), ("CR", "cr")):
        if upper.endswith(suffix) and any(ch.isdigit() for ch in upper[: -len(suffix)]):
            hint = sign
            text = text[: -len(suffix)].strip()
            break
    text = _CCY_AFFIX.sub("", text).strip()
    negative = False
    if text.startswith("(") and text.endswith(")"):
        negative, text = True, text[1:-1]
    if text.endswith("-") and len(text) > 1:
        negative, text = True, text[:-1]
    cleaned = _AMOUNT_CLEAN.sub("", text)
    if cleaned.startswith("-"):
        negative, cleaned = True, cleaned[1:]
    if decimal_mark == ",":
        cleaned = cleaned.replace(".", "").replace(",", ".")
    else:
        cleaned = cleaned.replace(",", "")
    if not cleaned or cleaned.count(".") > 1 or "-" in cleaned:
        raise ValueError(value)
    try:
        number = Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError(value) from exc
    return (-number if negative else number), hint


def parse_direction(value: str) -> Optional[str]:
    v = (value or "").strip().lower()
    if not v:
        return None
    if v in ("dr", "d", "debit", "withdrawal", "payment", "out", "paid") or v.startswith("debit") or v.startswith("dr"):
        return "out"
    if v in ("cr", "c", "credit", "deposit", "receipt", "in", "received") or v.startswith("credit") or v.startswith("cr"):
        return "in"
    return None


def parse_currency(value: str) -> Optional[str]:
    v = (value or "").strip().upper()
    if not v:
        return None
    if v in CURRENCY_SYMBOLS:
        return CURRENCY_SYMBOLS[v]
    return v if re.fullmatch(r"[A-Z]{3}", v) else None


# ---------------------------------------------------------------------------
# mapping suggestions
# ---------------------------------------------------------------------------

def _looks_numeric(values: List[str]) -> float:
    sample = [v for v in values if v][:200]
    if not sample:
        return 0.0
    ok = 0
    for v in sample:
        try:
            if parse_amount(v)[0] is not None:
                ok += 1
        except ValueError:
            pass
    return ok / len(sample)


def suggest_mapping(headers: List[str], rows: List[List[str]]) -> Dict[str, Dict[str, object]]:
    """{field: {column, confidence: high|medium|low, reason}} for fields we could place."""
    columns = {h: [r[i] for r in rows[:500]] for i, h in enumerate(headers)}
    normalised = {h: normalise_header(h) for h in headers}
    used: set = set()
    out: Dict[str, Dict[str, object]] = {}
    # 1. exact synonym matches, in field priority order
    for key in FIELD_KEYS:
        for syn in SYNONYMS[key]:
            match = next((h for h in headers if normalised[h] == syn and h not in used), None)
            if match:
                out[key] = {"column": match, "confidence": "high", "reason": f"Header “{match}” is a known name for this field."}
                used.add(match)
                break
    # 2. partial matches (header contains a synonym word), checked against the values
    numeric_fields = {"amount", "debit", "credit", "balance"}
    for key in FIELD_KEYS:
        if key in out or (key == "amount" and ("debit" in out or "credit" in out)):
            continue
        for h in headers:
            if h in used:
                continue
            words = set(normalised[h].split("_"))
            if not any(syn in words or (len(syn) > 4 and syn in normalised[h]) for syn in SYNONYMS[key]):
                continue
            if key in numeric_fields and _looks_numeric(columns[h]) < 0.8:
                continue
            if key == "date":
                fmt, _ = detect_date_format(columns[h])
                if not fmt:
                    continue
            out[key] = {"column": h, "confidence": "medium", "reason": f"Header “{h}” resembles this field; please confirm."}
            used.add(h)
            break
    # 3. value-based: a date-like column / numeric column when headers gave nothing
    if "date" not in out:
        for h in headers:
            if h in used:
                continue
            fmt, _ = detect_date_format(columns[h])
            if fmt and sum(1 for v in columns[h] if parse_date(v, fmt)) >= 0.8 * max(1, sum(1 for v in columns[h] if v)):
                out["date"] = {"column": h, "confidence": "low", "reason": f"Values in “{h}” look like dates; please confirm."}
                used.add(h)
                break
    if not any(k in out for k in ("amount", "debit", "credit")):
        for h in headers:
            if h not in used and _looks_numeric(columns[h]) >= 0.9:
                out["amount"] = {"column": h, "confidence": "low", "reason": f"Values in “{h}” are numbers; please confirm this is the amount."}
                used.add(h)
                break
    # A single 'amount' plus debit/credit is contradictory: prefer debit/credit pairs.
    if "amount" in out and "debit" in out and "credit" in out:
        used.discard(out.pop("amount")["column"])
    return out
