"""Regex/deterministic extraction of structured invoice fields."""
import re
from datetime import date, datetime
from typing import Dict, Iterable, List, Optional

from app.models.invoice_schemas import ExtractedField, InvoiceData, InvoiceLineItem, OCRResult

_MONEY = r"(?:₹|Rs\.?|INR|USD|\$)?\s*([\d,]+(?:\.\d{1,2})?)"

def _money(text: str, labels: Iterable[str]) -> Optional[float]:
    pattern = r"\b(?:" + "|".join(labels) + r")\b\s*[:\-]?\s*" + _MONEY
    match = re.search(pattern, text, re.I)
    return round(float(match.group(1).replace(",", "")), 2) if match else None


def _field(value, confidence=0.85, status="EXTRACTED"):
    return ExtractedField(value=value, confidence=confidence, verification_status=status)


def extract_invoice(ocr_results: List[OCRResult], invoice_id: str, source_document_id: Optional[str] = None) -> InvoiceData:
    text = "\n".join(result.text for result in ocr_results)
    vendor = None
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    for line in lines[:5]:
        if not re.search(r"invoice|tax invoice|gstin|date", line, re.I):
            vendor = line
            break
    invoice_number_match = re.search(r"(?:invoice\s*(?:no|number)|inv\.?\s*#?)\s*[:\-]?\s*([A-Z0-9][A-Z0-9\-/]+)", text, re.I)
    gstin_match = re.search(r"\b[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b", text, re.I)
    date_match = re.search(r"(?:invoice\s*)?date\s*[:\-]?\s*(\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}[/-]\d{1,2}[/-]\d{1,2})", text, re.I)
    parsed_date = None
    if date_match:
        raw = date_match.group(1).replace("/", "-")
        for fmt in ("%d-%m-%Y", "%d-%m-%y", "%Y-%m-%d"):
            try:
                parsed_date = datetime.strptime(raw, fmt).date()
                break
            except ValueError:
                continue
    subtotal = _money(text, ["subtotal", "taxable value", "taxable amount"])
    cgst = _money(text, ["cgst"])
    sgst = _money(text, ["sgst"])
    igst = _money(text, ["igst"])
    total_tax = _money(text, ["total tax", "tax amount", "gst total"])
    if total_tax is None and (cgst is not None or sgst is not None or igst is not None):
        total_tax = round((cgst or 0) + (sgst or 0) + (igst or 0), 2)
    total_amount = _money(text, ["grand total", "total amount", "invoice total", "net payable", "total"])
    currency = "USD" if "$" in text or re.search(r"\bUSD\b", text, re.I) else "INR"
    values = {
        "vendor": vendor, "invoice_number": invoice_number_match.group(1) if invoice_number_match else None,
        "invoice_date": parsed_date, "gstin": gstin_match.group(0).upper() if gstin_match else None,
        "subtotal": subtotal, "cgst": cgst, "sgst": sgst, "igst": igst, "total_tax": total_tax,
        "total_amount": total_amount, "currency": currency,
    }
    confidence = {name: _field(value, 0.9 if value is not None else 0.0, "EXTRACTED" if value is not None else "MISSING") for name, value in values.items()}
    return InvoiceData(invoice_id=invoice_id, raw_text=text, source_document_id=source_document_id, field_confidence=confidence, **values)
