"""Explainable duplicate-invoice detection.

Statuses, strongest first:
  EXACT_DUPLICATE     the same file (identical SHA-256) is already stored for the organisation
  POSSIBLE_DUPLICATE  same supplier GSTIN and invoice number, or a weighted score >= 0.75
  REQUIRES_REVIEW     weighted score >= 0.5, or same vendor + date + very similar text
  NOT_DUPLICATE / NO_MATCH

Weighted score = 0.35 invoice number (normalised exact) + 0.25 vendor (fuzzy) + 0.25 total (exact)
+ 0.10 date (exact) + 0.05 text similarity. An equal amount alone can never reach REQUIRES_REVIEW,
and two different supplier GSTINs mean different suppliers (not a duplicate unless the file is
identical). Suspected duplicates are reported, never deleted.
"""
import re
from typing import Any, Dict, List, Optional

from rapidfuzz.fuzz import ratio

from app.models.invoice_schemas import DuplicateDetectionResult, InvoiceData, ReconciliationSignal


def perceptual_hash_similarity(first_image: bytes, second_image: bytes) -> float:
    """Return a normalized perceptual-hash similarity for two invoice images."""
    import io
    import imagehash
    from PIL import Image

    first = imagehash.phash(Image.open(io.BytesIO(first_image)))
    second = imagehash.phash(Image.open(io.BytesIO(second_image)))
    return max(0.0, 1.0 - (first - second) / len(first.hash) ** 2)


def normalise_invoice_number(value: Optional[str]) -> str:
    """'INV/0042', 'inv-42', 'INV 42' and 'SV/2025/0042' vs 'SV-2025-42' compare equal; empty when absent.
    Leading zeros are dropped in each number group (before separators are removed)."""
    groups = re.split(r"[^A-Z0-9]+", (value or "").upper())
    return "".join(re.sub(r"(?<=[A-Z])0+(?=\d)|^0+(?=\d)", "", g) for g in groups if g)


def _signals(invoice: InvoiceData, candidate: InvoiceData, ocr_similarity: Optional[float]) -> Dict[str, Any]:
    a, b = normalise_invoice_number(invoice.invoice_number), normalise_invoice_number(candidate.invoice_number)
    number = 1.0 if a and a == b else 0.0
    vendor = ratio((invoice.vendor or "").lower(), (candidate.vendor or "").lower()) / 100 if invoice.vendor and candidate.vendor else 0.0
    amount = 1.0 if invoice.total_amount is not None and invoice.total_amount == candidate.total_amount else 0.0
    date_score = 1.0 if invoice.invoice_date and invoice.invoice_date == candidate.invoice_date else 0.0
    text = ocr_similarity if ocr_similarity is not None else (ratio(invoice.raw_text.lower(), candidate.raw_text.lower()) / 100 if invoice.raw_text and candidate.raw_text else 0.0)
    gstins = (invoice.gstin or "").upper(), (candidate.gstin or "").upper()
    return {"number": number, "vendor": vendor, "amount": amount, "date": date_score, "text": text,
            "same_gstin": bool(gstins[0]) and gstins[0] == gstins[1], "different_gstin": bool(gstins[0] and gstins[1]) and gstins[0] != gstins[1],
            "score": number * .35 + vendor * .25 + amount * .25 + date_score * .1 + text * .05}


def _status(s: Dict[str, Any]) -> str:
    if s["different_gstin"]:
        return "NOT_DUPLICATE"
    if (s["same_gstin"] and s["number"]) or s["score"] >= .75:
        return "POSSIBLE_DUPLICATE"
    near_duplicate = s["vendor"] >= .6 and s["date"] >= .8 and s["text"] >= .8
    return "REQUIRES_REVIEW" if s["score"] >= .5 or near_duplicate else "NOT_DUPLICATE"


_RANK = {"POSSIBLE_DUPLICATE": 3, "REQUIRES_REVIEW": 2, "NOT_DUPLICATE": 1}


def detect_duplicate(invoice: InvoiceData, candidates: List[InvoiceData], ocr_similarity: Optional[float] = None) -> DuplicateDetectionResult:
    best = None
    for candidate in candidates:
        s = _signals(invoice, candidate, ocr_similarity)
        status = _status(s)
        key = (_RANK[status], s["score"])
        # The status and explanation come from the same (best) candidate.
        if best is None or key > best[0]:
            best = (key, candidate, s, status)
    if best is None:
        return DuplicateDetectionResult(invoice_id=invoice.invoice_id, status="NO_MATCH", duplicate_score=0, explanation="No candidate invoices supplied")
    _, candidate, s, status = best
    signals = [ReconciliationSignal(name="invoice_number", score=s["number"], weight=.35, detail="Invoice numbers equal after normalisation"),
               ReconciliationSignal(name="vendor", score=round(s["vendor"], 4), weight=.25, detail="Fuzzy vendor similarity"),
               ReconciliationSignal(name="amount", score=s["amount"], weight=.25, detail="Exact total amount match"),
               ReconciliationSignal(name="date", score=s["date"], weight=.1, detail="Invoice date match"),
               ReconciliationSignal(name="ocr_text", score=round(s["text"], 4), weight=.05, detail="Text similarity")]
    parts = [f"{x.name}={x.score:.0%}" for x in signals if x.score > 0]
    if s["same_gstin"]:
        parts.insert(0, "same supplier GSTIN")
    if s["different_gstin"]:
        parts.insert(0, "different supplier GSTINs")
    return DuplicateDetectionResult(invoice_id=invoice.invoice_id, status=status, duplicate_score=round(min(1.0, s["score"]), 4),
                                    matched_invoice_id=candidate.invoice_id, signals=signals,
                                    explanation="; ".join(parts) or "No strong duplicate signals")


def check_against_stored(invoice: InvoiceData, file_sha256: Optional[str], records: List[Dict[str, Any]]) -> DuplicateDetectionResult:
    """Compare an invoice with the organisation's other stored invoices (server-side, no caller input)."""
    others = [r for r in records if r.get("invoice_id") != invoice.invoice_id]
    if file_sha256:
        same_file = next((r for r in others if r.get("file_sha256") == file_sha256), None)
        if same_file:
            return DuplicateDetectionResult(invoice_id=invoice.invoice_id, status="EXACT_DUPLICATE", duplicate_score=1.0,
                                            matched_invoice_id=same_file["invoice_id"],
                                            explanation=f"Identical file already uploaded as {same_file.get('filename') or same_file['invoice_id']} (same SHA-256).")
    candidates = []
    for record in others:
        try:
            candidates.append(InvoiceData(**record["extracted"]))
        except Exception:  # noqa: BLE001 - unreadable records cannot be compared; they are reported elsewhere
            continue
    if not candidates:
        return DuplicateDetectionResult(invoice_id=invoice.invoice_id, status="NO_MATCH", duplicate_score=0, explanation="No other invoices stored for this organisation")
    return detect_duplicate(invoice, candidates)
