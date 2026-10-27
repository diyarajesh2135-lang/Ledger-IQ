"""GST input tax credit (ITC) reconciliation: purchase register vs GSTR-2B.

Deterministic and explainable: every row ends in one status with the reasons that put it there.

  matched     same supplier GSTIN and invoice number; taxable value and each tax head agree within tolerance
  mismatch    same GSTIN and invoice number, but an amount differs (reasons list each difference)
  probable    same GSTIN, invoice numbers differ only in formatting/prefix or the amounts and dates agree;
              a person should confirm the pairing
  books_only  in the purchase register, not in GSTR-2B: the supplier has not reported it, ITC is at risk
  gstr2b_only in GSTR-2B, not in the purchase register: invoice not yet booked (or not yours)

Suggested ITC is the lower of books and GSTR-2B per tax head for matched/probable invoices where GSTR-2B
shows ITC as available. It is a working figure for the accountant to review, not a filing.

Special cases (deterministic; the accountant decides):
  reverse charge   GSTR-2B `rev = Y` or a reverse-charge column in the register. The recipient pays this tax in
                   cash first, so it is kept out of suggested ITC (bucket `reverse_charge`).
  credit / debit   GSTR-2B `cdnr` notes and a document-type column (or negative amounts) in the register. Notes
  notes            match only notes of the same type and number; credit notes REDUCE ITC (the larger of books and
                   GSTR-2B is reversed, bucket `credit_notes`), debit notes add to it like invoices.
  Sec 17(5)        Register rows whose description/ledger names a commonly blocked category (motor vehicles, food
                   and catering, club membership, ...) are flagged "possibly blocked" and kept out of suggested ITC
                   (bucket `possibly_blocked`). This is a keyword flag, not a legal determination.
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from difflib import SequenceMatcher
from typing import Any, Dict, List, Optional, Tuple

from app.imports.fields import detect_date_format, normalise_header, parse_amount, parse_date
from app.imports.parsing import ParseError, parse_file

HEADS = ("igst", "cgst", "sgst", "cess")
AMOUNT_FIELDS = ("taxable",) + HEADS + ("total",)

SYNONYMS: Dict[str, Tuple[str, ...]] = {
    "gstin": ("gstin", "gstin_of_supplier", "supplier_gstin", "gstin_uin_of_supplier", "ctin", "party_gstin", "vendor_gstin",
              "gstin_uin", "gst_no", "gst_number", "gstin_no", "supplier_gst_no"),
    "supplier": ("supplier_name", "trade_name", "trade_legal_name", "legal_name_of_supplier", "trade_legal_name_of_the_supplier",
                 "party_name", "vendor_name", "vendor", "supplier", "party", "name_of_supplier", "trdnm", "particulars"),
    "invoice_no": ("invoice_number", "invoice_no", "inv_no", "bill_no", "bill_number", "document_number", "invoice", "supplier_invoice_no",
                   "inum", "doc_no", "supplier_invoice_number", "vendor_invoice_no", "voucher_ref_no", "reference_no"),
    "invoice_date": ("invoice_date", "inv_date", "bill_date", "document_date", "doc_date", "date", "dt", "voucher_date", "supplier_invoice_date"),
    "taxable": ("taxable_value", "taxable_amount", "taxable", "txval", "assessable_value", "taxable_val"),
    "igst": ("igst", "integrated_tax", "igst_amount", "integrated_tax_amount", "igst_amt"),
    "cgst": ("cgst", "central_tax", "cgst_amount", "central_tax_amount", "cgst_amt"),
    "sgst": ("sgst", "state_ut_tax", "sgst_utgst", "state_tax", "sgst_amount", "utgst", "sgst_ut_tax", "sgst_amt", "state_ut_tax_amount"),
    "cess": ("cess", "cess_amount", "cess_amt"),
    "total": ("invoice_value", "total", "invoice_amount", "total_amount", "gross_amount", "val", "total_invoice_value", "bill_amount"),
    "itc_available": ("itc_availability", "itc_available", "itcavl", "eligible_for_itc"),
    "itc_reason": ("reason", "rsn", "itc_unavailability_reason", "reason_for_itc_unavailability"),
    "doc_type": ("document_type", "doc_type", "note_type", "type_of_note", "type_of_document", "voucher_type"),
    "reverse_charge": ("reverse_charge", "rcm", "reverse_charge_applicable", "supply_attract_reverse_charge", "rev"),
    "description": ("description", "nature_of_expense", "expense_head", "ledger", "ledger_name", "item_description", "narration", "category"),
}
# Section 17(5) CGST Act: categories whose credit is commonly blocked. Matching is by keyword in the
# register's description; the result is a prompt to check, since exceptions apply.
BLOCKED_17_5 = (
    (r"\bmotor\s*(?:car|vehicle)s?\b|\bcar\s*(?:purchase|hire|rental|lease)\b", "motor vehicles (s.17(5)(a))"),
    (r"\b(?:food|beverages?|catering|restaurant|meals?)\b", "food, beverages and catering (s.17(5)(b)(i))"),
    (r"\b(?:beauty|cosmetic|plastic\s*surgery|health\s*services?)\b", "beauty, cosmetic and health services (s.17(5)(b)(i))"),
    (r"\bmembership\b", "membership of a club or fitness centre (s.17(5)(b)(ii))"),
    (r"\b(?:life|health)\s*insurance\b", "life or health insurance (s.17(5)(b)(i))"),
    (r"\b(?:leave\s*travel|ltc|travel\s*benefits?|employee\s*(?:holiday|vacation))\b", "travel benefits to employees (s.17(5)(b)(iii))"),
    (r"\b(?:construction|civil\s*works?|works\s*contract)\b.*\b(?:building|office|premises|immovable|property)\b", "works contract / construction of immovable property (s.17(5)(c)-(d))"),
    (r"\b(?:gifts?|free\s*samples?|personal\s*(?:use|consumption))\b", "gifts, free samples or personal consumption (s.17(5)(h))"),
)


def blocked_category(text: str) -> Optional[str]:
    for pattern, label in BLOCKED_17_5:
        if re.search(pattern, text or "", re.I):
            return label
    return None


def _doc_type(value: str) -> Optional[str]:
    v = (value or "").strip().lower()
    if not v:
        return None
    if "credit" in v or v in ("c", "cn", "cr", "cdn-c"):
        return "credit_note"
    if "debit" in v or v in ("d", "dn", "dr", "cdn-d"):
        return "debit_note"
    return "invoice"
REQUIRED = ("gstin", "invoice_no")
_GSTIN_RE = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
_B36 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


class GSTError(Exception):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.message, self.status = message, status


def gstin_checksum(first14: str) -> str:
    total = 0
    for i, ch in enumerate(first14):
        product = _B36.index(ch) * (1 if i % 2 == 0 else 2)
        total += product // 36 + product % 36
    return _B36[(36 - total % 36) % 36]


def gstin_valid(gstin: str) -> bool:
    return bool(_GSTIN_RE.match(gstin)) and gstin_checksum(gstin[:14]) == gstin[14]


def invoice_key(value: str) -> str:
    """Comparable invoice number: case/separators ignored, leading zeros of number groups dropped."""
    text = re.sub(r"[^A-Z0-9]+", " ", (value or "").upper()).split()
    return "".join(part.lstrip("0") or "0" if part.isdigit() else part for part in text)


def _longest_number(value: str) -> Optional[int]:
    runs = re.findall(r"\d+", value or "")
    return int(max(runs, key=len)) if runs else None


def _clean_header(h: str) -> str:
    n = normalise_header(h)
    return re.sub(r"_(rs|inr|amount_rs)$", "", n)


@dataclass
class Doc:
    side: str
    rows: List[int]
    gstin: str
    supplier: str
    invoice_no: str
    key: str
    date: Optional[str]
    amounts: Dict[str, Decimal]
    itc_available: Optional[bool] = None
    itc_reason: Optional[str] = None
    lines: int = 1
    notes: List[str] = field(default_factory=list)
    doc_type: str = "invoice"          # invoice | credit_note | debit_note
    reverse_charge: bool = False
    blocked_reason: Optional[str] = None

    @property
    def tax(self) -> Decimal:
        return sum((self.amounts[h] for h in HEADS), Decimal(0))

    def public(self) -> Dict[str, Any]:
        return {"rows": self.rows, "gstin": self.gstin, "supplier": self.supplier, "invoice_no": self.invoice_no, "date": self.date,
                **{k: float(v) for k, v in self.amounts.items()}, "tax": float(self.tax), "lines": self.lines,
                "itc_available": self.itc_available, "itc_reason": self.itc_reason, "doc_type": self.doc_type,
                "reverse_charge": self.reverse_charge, "blocked_reason": self.blocked_reason}


# ---------------------------------------------------------------------------
# reading files
# ---------------------------------------------------------------------------

def _map_columns(headers: List[str]) -> Dict[str, int]:
    norm = [_clean_header(h) for h in headers]
    mapping: Dict[str, int] = {}
    for fieldname, syns in SYNONYMS.items():  # synonyms are in priority order ("invoice_date" before a bare "date")
        for syn in syns:
            i = next((i for i, h in enumerate(norm) if h == syn and i not in mapping.values()), None)
            if i is not None:
                mapping[fieldname] = i
                break
    for fieldname in ("gstin", "igst", "cgst", "sgst", "cess", "taxable"):  # partial names, e.g. "igst_paid", "gstin_of_party"
        if fieldname not in mapping:
            needle = {"taxable": "taxable"}.get(fieldname, fieldname)
            for i, h in enumerate(norm):
                if needle in h.split("_") and i not in mapping.values():
                    mapping[fieldname] = i
                    break
    return mapping


def _score(cells: List[str]) -> int:
    return len(_map_columns(cells))


def read_table(content: bytes, filename: str, side: str) -> Tuple[List[Doc], List[Dict[str, Any]], Dict[str, str]]:
    """Read a purchase register or GSTR-2B (CSV/XLSX, or GSTR-2B JSON from the GST portal)."""
    ext = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext == ".json":
        return _read_2b_json(content), [], {"format": "GSTR-2B JSON (GST portal)"}
    try:
        first = parse_file(content, ext, header_row=0)
    except ParseError as exc:
        raise GSTError(f"{filename}: {exc}") from exc
    candidates = [first.headers] + first.rows[:25]
    best = max(range(len(candidates)), key=lambda i: (_score(candidates[i]), -i))
    table = parse_file(content, ext, header_row=best) if best else first
    mapping = _map_columns(table.headers)
    missing = [f for f in REQUIRED if f not in mapping]
    if missing:
        raise GSTError(f"{filename}: could not find a column for {', '.join(m.replace('_', ' ') for m in missing)}. "
                       f"Columns found: {', '.join(table.headers[:12])}.")
    if not any(h in mapping for h in HEADS):
        raise GSTError(f"{filename}: no tax columns (IGST, CGST, SGST or cess) were found.")
    date_col = mapping.get("invoice_date")
    fmt = detect_date_format([r[date_col] for r in table.rows])[0] if date_col is not None else None

    docs: List[Doc] = []
    skipped: List[Dict[str, Any]] = []
    for values, src in zip(table.rows, table.source_rows):
        get = lambda f: (values[mapping[f]].strip() if f in mapping and mapping[f] < len(values) else "")  # noqa: E731
        gstin, inv = re.sub(r"\s+", "", get("gstin").upper()), get("invoice_no")
        if not gstin and not inv:
            continue
        if re.match(r"^(total|grand total|sub total)", (get("supplier") or gstin or inv).lower()):
            continue
        if not gstin or not inv:
            skipped.append({"row": src, "reason": "No supplier GSTIN." if not gstin else "No invoice number."})
            continue
        amounts: Dict[str, Decimal] = {}
        bad = None
        negative = False
        for f in AMOUNT_FIELDS:
            raw = get(f)
            value, err = parse_amount(raw) if raw else (Decimal(0), None)
            if err:
                bad = f"{f.upper() if f in HEADS else f.title()} '{raw}' is not a number."
                break
            negative = negative or (value or Decimal(0)) < 0
            amounts[f] = abs(value or Decimal(0))
        if bad:
            skipped.append({"row": src, "reason": bad})
            continue
        if not amounts["total"]:
            amounts["total"] = amounts["taxable"] + sum(amounts[h] for h in HEADS)
        d = parse_date(get("invoice_date"), fmt) if fmt else None
        avail = get("itc_available").lower()
        stated_type = _doc_type(get("doc_type"))
        doc_type = stated_type or ("credit_note" if negative else "invoice")
        notes = ["Negative amounts: treated as a credit note."] if negative and not stated_type else []
        docs.append(Doc(side=side, rows=[src], gstin=gstin, supplier=get("supplier"), invoice_no=inv, key=invoice_key(inv),
                        date=d.isoformat() if d else None, amounts=amounts,
                        itc_available=(False if avail in ("n", "no", "false", "0") else True) if side == "2b" else None,
                        itc_reason=get("itc_reason") or None, notes=notes, doc_type=doc_type,
                        reverse_charge=get("reverse_charge").lower() in ("y", "yes", "true", "1"),
                        blocked_reason=blocked_category(get("description")) if side == "books" and doc_type != "credit_note" else None))
    if not docs:
        raise GSTError(f"{filename}: no invoice rows were found.")
    cols = {f: table.headers[i] for f, i in mapping.items()}
    return docs, skipped, {"format": "Table (" + ext.lstrip(".").upper() + ")", **{f"column_{k}": v for k, v in cols.items()}}


def _read_2b_json(content: bytes) -> List[Doc]:
    try:
        payload = json.loads(content.decode("utf-8-sig"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise GSTError("The GSTR-2B JSON could not be read.") from exc
    data = payload.get("data", payload) if isinstance(payload, dict) else {}
    docdata = data.get("docdata") or {}
    b2b = docdata.get("b2b") or data.get("b2b") or []
    cdnr = docdata.get("cdnr") or data.get("cdnr") or []
    docs: List[Doc] = []
    n = 0
    sections = [(s, s.get("inv", []), "inum", lambda inv: "invoice") for s in b2b]
    sections += [(s, s.get("nt", []), "ntnum", lambda nt: "credit_note" if str(nt.get("ntty", "C")).upper() == "C" else "debit_note") for s in cdnr]
    for supplier, entries, number_key, kind in sections:
        gstin = str(supplier.get("ctin", "")).upper()
        for inv in entries:
            n += 1
            amounts = {f: Decimal(0) for f in AMOUNT_FIELDS}
            items = inv.get("items") or [inv]
            for item in items:
                amounts["taxable"] += Decimal(str(item.get("txval", 0) or 0))
                for h in HEADS:
                    amounts[h] += Decimal(str(item.get(h, 0) or 0))
            amounts["total"] = Decimal(str(inv.get("val", 0) or 0)) or amounts["taxable"] + sum(amounts[h] for h in HEADS)
            d = parse_date(str(inv.get("dt", "")), "%d-%m-%Y") or parse_date(str(inv.get("dt", "")), "%Y-%m-%d")
            number = str(inv.get(number_key, "") or inv.get("inum", ""))
            docs.append(Doc(side="2b", rows=[n], gstin=gstin, supplier=str(supplier.get("trdnm", "")), invoice_no=number,
                            key=invoice_key(number), date=d.isoformat() if d else None, amounts=amounts,
                            itc_available=str(inv.get("itcavl", "Y")).upper() != "N", itc_reason=inv.get("rsn") or None,
                            doc_type=kind(inv), reverse_charge=str(inv.get("rev", "N")).upper() == "Y"))
    if not docs:
        raise GSTError("The GSTR-2B JSON has no B2B invoices or credit/debit notes.")
    return docs


def _combine(docs: List[Doc]) -> Tuple[List[Doc], List[str]]:
    """Rows sharing GSTIN + invoice number are one invoice (multi-rate lines)."""
    grouped: Dict[Tuple[str, str], Doc] = {}
    notes = []
    for d in docs:
        k = (d.gstin, d.doc_type, d.key)
        if k in grouped:
            g = grouped[k]
            for f in AMOUNT_FIELDS:
                g.amounts[f] += d.amounts[f]
            g.rows += d.rows
            g.lines += 1
            if d.itc_available is False:
                g.itc_available = False
            g.reverse_charge = g.reverse_charge or d.reverse_charge
            g.blocked_reason = g.blocked_reason or d.blocked_reason
        else:
            grouped[k] = d
    multi = [g for g in grouped.values() if g.lines > 1]
    if multi:
        notes.append(f"{len(multi)} invoice(s) span several rows (e.g. several tax rates); their rows were added together.")
    return list(grouped.values()), notes


# ---------------------------------------------------------------------------
# matching
# ---------------------------------------------------------------------------

def _money(v: Decimal) -> str:
    return f"₹{v:,.2f}"


def _diff(label: str, books: Decimal, g: Decimal) -> str:
    word = "higher" if books > g else "lower"
    return f"{label} is {_money(abs(books - g))} {word} in books than in GSTR-2B (books {_money(books)}, GSTR-2B {_money(g)})."


def _compare(b: Doc, g: Doc, tol: Decimal, date_days: int) -> Tuple[List[str], List[str]]:
    reasons, notes = [], []
    if abs(b.amounts["taxable"] - g.amounts["taxable"]) > tol:
        reasons.append(_diff("Taxable value", b.amounts["taxable"], g.amounts["taxable"]))
    head_diffs = [h for h in HEADS if abs(b.amounts[h] - g.amounts[h]) > tol]
    if head_diffs:
        if abs(b.tax - g.tax) <= tol and set(head_diffs) & {"igst"}:
            reasons.append("Same total tax but a different split: " + ("IGST in books, CGST+SGST in GSTR-2B." if b.amounts["igst"] > g.amounts["igst"] else "CGST+SGST in books, IGST in GSTR-2B.") + " Check the place of supply.")
        else:
            for h in head_diffs:
                reasons.append(_diff(h.upper(), b.amounts[h], g.amounts[h]))
    if b.date and g.date and b.date != g.date:
        days = abs((date.fromisoformat(b.date) - date.fromisoformat(g.date)).days)
        (reasons if days > date_days else notes).append(f"Invoice date differs by {days} day(s) ({b.date} in books, {g.date} in GSTR-2B).")
    return reasons, notes


def reconcile(books: List[Doc], gstr2b: List[Doc], tolerance: float = 1.0, date_days: int = 30) -> Dict[str, Any]:
    tol = Decimal(str(tolerance))
    books, book_notes = _combine(books)
    gstr2b, g_notes = _combine(gstr2b)
    by_key = {(g.gstin, g.doc_type, g.key): g for g in gstr2b}
    used: set = set()
    results: List[Dict[str, Any]] = []

    def emit(status: str, b: Optional[Doc], g: Optional[Doc], reasons: List[str], notes: List[str]):
        results.append({"status": status, "gstin": (b or g).gstin, "supplier": (b and b.supplier) or (g and g.supplier) or "",
                        "invoice_no": (b or g).invoice_no, "books": b.public() if b else None, "gstr2b": g.public() if g else None,
                        "reasons": reasons, "notes": notes})

    pending: List[Doc] = []
    for b in books:
        g = by_key.get((b.gstin, b.doc_type, b.key))
        if g is None:
            pending.append(b)
            continue
        used.add(id(g))
        reasons, notes = _compare(b, g, tol, date_days)
        if b.invoice_no.strip() != g.invoice_no.strip():
            notes.append(f"Invoice number written differently ('{b.invoice_no}' vs '{g.invoice_no}'); treated as the same.")
        emit("mismatch" if reasons else "matched", b, g, reasons, b.notes + notes)

    # second pass: same GSTIN, near-identical invoice numbers or same amounts close in date
    open_2b = [g for g in gstr2b if id(g) not in used]
    candidates = []
    for b in pending:
        for g in open_2b:
            if g.gstin != b.gstin or g.doc_type != b.doc_type:
                continue
            same_number = _longest_number(b.invoice_no) is not None and _longest_number(b.invoice_no) == _longest_number(g.invoice_no)
            similar = SequenceMatcher(None, b.key, g.key).ratio()
            amounts_agree = abs(b.tax - g.tax) <= tol and abs(b.amounts["taxable"] - g.amounts["taxable"]) <= tol
            days = abs((date.fromisoformat(b.date) - date.fromisoformat(g.date)).days) if b.date and g.date else 999
            score = (2 if same_number else 0) + (1 if similar >= 0.8 else 0) + (2 if amounts_agree else 0) + (1 if days <= 5 else 0)
            if (same_number or similar >= 0.8) and (amounts_agree or days <= 5) or (amounts_agree and days <= 5):
                candidates.append((score, similar, b, g))
    paired_b, paired_g = set(), set()
    for score, similar, b, g in sorted(candidates, key=lambda c: (-c[0], -c[1])):
        if id(b) in paired_b or id(g) in paired_g:
            continue
        paired_b.add(id(b)); paired_g.add(id(g))
        reasons, notes = _compare(b, g, tol, date_days)
        why = f"Invoice number '{b.invoice_no}' in books vs '{g.invoice_no}' in GSTR-2B (same supplier" + (", same amounts" if not reasons else "") + "). Confirm it is the same invoice."
        emit("probable", b, g, [why] + reasons, notes)
    for b in pending:
        if id(b) not in paired_b:
            emit("books_only", b, None, ["Not in GSTR-2B: the supplier has not reported this credit note; no ITC is at risk, but the reversal is still due."]
                 if b.doc_type == "credit_note" else ["Not in GSTR-2B: the supplier has not reported this invoice (or reported it in another period). ITC is at risk until it appears."], list(b.notes))
    for g in open_2b:
        if id(g) not in paired_g:
            emit("gstr2b_only", None, g, ["In GSTR-2B but not in the purchase register: book the invoice if it is yours, or query the supplier."], [])

    order = {"mismatch": 0, "probable": 1, "books_only": 2, "gstr2b_only": 3, "matched": 4}
    results.sort(key=lambda r: (order[r["status"]], r["supplier"].lower(), r["invoice_no"]))
    for i, r in enumerate(results, start=1):
        r["id"] = i
        g = r["gstr2b"]
        b = r["books"]
        if g and g["itc_available"] is False:
            r["notes"].append("GSTR-2B shows ITC as not available" + (f" ({g['itc_reason']})" if g.get("itc_reason") else "") + "; excluded from suggested ITC.")
        r["doc_type"] = (b or g)["doc_type"]
        if (b and b["reverse_charge"]) or (g and g["reverse_charge"]):
            r["notes"].append("Reverse charge: you pay this tax in cash; ITC can be claimed only after paying it, so it is not in suggested ITC.")
        if b and b["blocked_reason"]:
            r["notes"].append(f"Possibly blocked credit under section 17(5): {b['blocked_reason']}. Kept out of suggested ITC; check whether an exception applies.")
        if r["doc_type"] == "credit_note":
            r["notes"].append("Credit note: reduces ITC (the larger of books and GSTR-2B is shown as the reversal).")
    return {"rows": results, "summary": summarise(results), "notes": book_notes + g_notes}


def summarise(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    zero = lambda: {h: 0.0 for h in HEADS + ("total",)}  # noqa: E731
    itc = {k: zero() for k in ("books", "gstr2b", "suggested", "at_risk", "only_in_2b", "not_available",
                                "reverse_charge", "possibly_blocked", "credit_notes")}

    def add(bucket, values: Dict[str, float]):
        for h in HEADS:
            itc[bucket][h] += values[h]
            itc[bucket]["total"] += values[h]

    counts = defaultdict(int)
    vendors: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        counts[r["status"]] += 1
        b, g = r["books"], r["gstr2b"]
        if (b or g)["doc_type"] == "credit_note":
            # A credit note reduces ITC: the larger of the two figures is the reversal to make.
            add("credit_notes", {h: max(b[h] if b else 0.0, g[h] if g else 0.0) for h in HEADS})
            continue
        if b:
            add("books", b)
        if g:
            add("gstr2b" if g["itc_available"] is not False else "not_available", g)
        if (b and b["reverse_charge"]) or (g and g["reverse_charge"]):
            add("reverse_charge", b or g)
            continue
        if b and b["blocked_reason"] and r["status"] in ("matched", "mismatch", "probable"):
            add("possibly_blocked", {h: min(b[h], g[h]) for h in HEADS} if g else b)
            continue
        if r["status"] in ("matched", "mismatch", "probable") and b and g and g["itc_available"] is not False:
            add("suggested", {h: min(b[h], g[h]) for h in HEADS})
            add("at_risk", {h: max(b[h] - g[h], 0.0) for h in HEADS})
        elif r["status"] == "books_only":
            add("at_risk", b)
        elif r["status"] == "gstr2b_only" and g["itc_available"] is not False:
            add("only_in_2b", g)
        stake = sum(max(b[h] - (g[h] if g else 0.0), 0.0) for h in HEADS) if r["status"] in ("books_only", "mismatch") and b else 0.0
        if stake > 0.005:  # only invoices where ITC is actually short in GSTR-2B
            v = vendors.setdefault(r["gstin"], {"gstin": r["gstin"], "supplier": r["supplier"], "invoices": [], "tax_at_stake": 0.0})
            v["invoices"].append(r["invoice_no"])
            v["tax_at_stake"] += stake
    for bucket in itc.values():
        for k in bucket:
            bucket[k] = round(bucket[k], 2)
    follow = sorted(vendors.values(), key=lambda v: -v["tax_at_stake"])
    for v in follow:
        v["tax_at_stake"] = round(v["tax_at_stake"], 2)
    total = len(rows)
    return {"counts": {s: counts.get(s, 0) for s in ("matched", "mismatch", "probable", "books_only", "gstr2b_only")}, "total": total,
            "match_rate": round(100 * counts.get("matched", 0) / total, 1) if total else 0.0, "itc": itc, "vendor_followups": follow}


def run(books_content: bytes, books_name: str, b2b_content: bytes, b2b_name: str, tolerance: float = 1.0) -> Dict[str, Any]:
    books, books_skipped, books_meta = read_table(books_content, books_name, "books")
    gstr2b, b2b_skipped, b2b_meta = read_table(b2b_content, b2b_name, "2b")
    invalid = sorted({d.gstin for d in books + gstr2b if not gstin_valid(d.gstin)})
    result = reconcile(books, gstr2b, tolerance)
    result["inputs"] = {"books": {"filename": books_name, "invoices": len({(d.gstin, d.key) for d in books}), "skipped": books_skipped, **books_meta},
                        "gstr2b": {"filename": b2b_name, "invoices": len({(d.gstin, d.key) for d in gstr2b}), "skipped": b2b_skipped, **b2b_meta},
                        "tolerance": tolerance}
    if invalid:
        result["notes"].append(f"{len(invalid)} GSTIN(s) fail the format or check-digit test: {', '.join(invalid[:5])}" + ("…" if len(invalid) > 5 else "") + ". Check them with the supplier.")
    result["invalid_gstins"] = invalid
    return result
