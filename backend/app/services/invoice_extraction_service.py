"""Deterministic extraction of structured invoice fields, with explainable confidence.

For each field the extractor collects every candidate value in the text (a value next to a
known label, or a value that only matches the field's pattern), chooses one, and gives it a
heuristic confidence in [0, 1] built from the evidence below. The reasons are kept with the
field so a reviewer can see why a value is trusted or not.

    start   0.75 labelled ("Invoice No: …") · 0.60 OCR-tolerant label ("nvoice N0") · 0.50 pattern only
    × OCR   mean recognition confidence of the source line, when the engine reports one
            (a PDF text layer has exact characters and no OCR factor)
    + 0.10  value has a valid format (GSTIN check digit, real calendar date, parsable amount)
    − 0.35  value has an invalid format (e.g. GSTIN check digit fails)
    − 0.25  several different candidates for the same field (conflict)
    ± 0.10  amounts that do / do not satisfy subtotal + taxes = total (±1)
    clamped to [0.05, 0.99] when a value is found; a missing field has value None,
    confidence 0 and status MISSING (missing is not the same as low confidence).

This is a transparent heuristic, not a calibrated probability, and agreement with the
arithmetic is not proof that a value is right.
"""
import math
import re
from datetime import date, datetime
from typing import Dict, Iterable, List, Optional, Tuple

from app.models.invoice_schemas import ExtractedField, InvoiceData, InvoiceLineItem, OCRResult

_AMOUNT = r"(?:₹|Rs\.?|INR|USD|\$)?\s*(-?[\d,]+(?:\.\d{1,2})?)"
_GSTIN = re.compile(r"\b[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b", re.I)
_DATE_VALUE = r"(\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}|\d{4}[/.-]\d{1,2}[/.-]\d{1,2}|\d{1,2}[ -](?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*[ -,]*\d{2,4})"
_DATE_FORMATS = ("%d-%m-%Y", "%d-%m-%y", "%Y-%m-%d", "%d-%b-%Y", "%d-%B-%Y", "%d-%b-%y")

LABELS: Dict[str, Tuple[str, ...]] = {
    "invoice_number": (r"invoice\s*(?:no|number|#)\.?", r"inv\.?\s*(?:no|#)\.?", r"bill\s*(?:no|number)\.?"),
    "invoice_date": (r"invoice\s*date", r"date\s*of\s*invoice", r"bill\s*date", r"(?<!due\s)(?<!due)\bdate"),
    "due_date": (r"due\s*date", r"payment\s*due", r"pay\s*by"),
    "subtotal": (r"sub\s*-?\s*total", r"taxable\s*(?:value|amount)", r"amount\s*before\s*tax"),
    "cgst": (r"cgst(?:\s*@?\s*[\d.]+\s*%)?",),
    "sgst": (r"(?:sgst|utgst)(?:\s*@?\s*[\d.]+\s*%)?",),
    "igst": (r"igst(?:\s*@?\s*[\d.]+\s*%)?",),
    "total_tax": (r"total\s*tax", r"tax\s*amount", r"gst\s*total", r"total\s*gst"),
    "total_amount": (r"grand\s*total", r"total\s*amount(?:\s*payable)?", r"invoice\s*total", r"net\s*payable", r"amount\s*payable", r"(?<!sub)(?<!sub\s)\btotal"),
}
# Labels as OCR often misreads them (dropped first letter, l/I/1 and O/0 swaps). Used only when
# no exact label is found, and scored lower ("OCR-tolerant label").
FUZZY_LABELS: Dict[str, Tuple[str, ...]] = {
    "invoice_number": (r"[il1|]?nvo[il1|]ce\s*(?:n[o0]|number|#)\.?",),
    "invoice_date": (r"[il1|]?nvo[il1|]ce\s*d[a@]te",),
    "subtotal": (r"s?ub\s*-?\s*tota[l1]", r"t?axab[l1]e\s*(?:va[l1]ue|am[o0]unt)"),
    "total_amount": (r"grand\s*tota[l1]", r"(?<!sub)\btota[l1]\s*am[o0]unt", r"(?<![a-z])tota1"),
}
BUYER_HINT = re.compile(r"\b(bill(?:ed)?\s*to|buyer|customer|recipient|ship(?:ped)?\s*to|consignee)\b", re.I)
HEADER_WORDS = re.compile(r"invoice|tax\s*invoice|gstin|date|bill\s*to|original|duplicate|page\s*\d", re.I)
MONEY_FIELDS = ("subtotal", "cgst", "sgst", "igst", "total_tax", "total_amount")
LINE_ITEM = re.compile(r"^(?P<desc>[A-Za-z].{2,}?)\s+(?P<qty>\d+(?:\.\d+)?)\s+(?:x\s*)?" + r"(?:₹|Rs\.?)?\s*(?P<rate>[\d,]+(?:\.\d{1,2})?)\s+(?:₹|Rs\.?)?\s*(?P<amount>[\d,]+(?:\.\d{1,2})?)\s*$")


def _parse_amount(raw: str) -> Optional[float]:
    try:
        value = float(raw.replace(",", ""))
    except ValueError:
        return None
    return round(value, 2) if math.isfinite(value) else None


def _parse_date(raw: str) -> Optional[date]:
    text = re.sub(r"[/.\s,]+", "-", raw.strip()).strip("-")
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def gstin_valid(gstin: str) -> bool:
    from app.gst.recon import gstin_valid as _valid  # the check-digit algorithm used by GST reconciliation
    return _valid(gstin)


class _Line:
    def __init__(self, index: int, text: str, ocr_confidence: Optional[float]):
        self.index, self.text, self.ocr_confidence = index, text, ocr_confidence


def _lines(ocr_results: List[OCRResult]) -> List[_Line]:
    """Text lines with the recognition confidence of the OCR token(s) they came from, if any."""
    lines: List[_Line] = []
    for result in ocr_results:
        token_conf: Dict[str, List[float]] = {}
        for token in result.tokens:
            token_conf.setdefault(token.text.strip(), []).append(token.confidence)
        for raw in result.text.splitlines():
            text = raw.strip()
            if not text:
                continue
            confs = token_conf.get(text)
            ocr = (sum(confs) / len(confs)) if confs else None
            lines.append(_Line(len(lines), text, None if result.engine == "pdf_text_layer" else ocr))
    return lines


class _Candidate:
    def __init__(self, value, line: _Line, labelled: bool, raw: str, fuzzy: bool = False):
        self.value, self.line, self.labelled, self.raw, self.fuzzy = value, line, labelled, raw, fuzzy


def _labelled(lines: List[_Line], field: str, value_pattern: str, parse) -> List[_Candidate]:
    def search(labels: Tuple[str, ...], fuzzy: bool) -> List[_Candidate]:
        found: List[_Candidate] = []
        pattern = re.compile(r"(?:" + "|".join(labels) + r")\s*[:\-#]?\s*" + value_pattern, re.I)
        for line in lines:
            for match in pattern.finditer(line.text):
                value = parse(match.group(1))
                if value is not None:
                    found.append(_Candidate(value, line, True, match.group(0), fuzzy))
        return found
    return search(LABELS[field], False) or (search(FUZZY_LABELS[field], True) if field in FUZZY_LABELS else [])


def _field(candidates: List[_Candidate], *, valid=None, reasons: Optional[List[str]] = None) -> ExtractedField:
    """Choose a candidate and score it. ``valid`` returns True/False/None for format validity."""
    if not candidates:
        return ExtractedField(value=None, confidence=0.0, verification_status="MISSING", reasons=["No candidate value was found in the text."])
    labelled = [c for c in candidates if c.labelled]
    chosen = (labelled or candidates)[0]
    why = list(reasons or [])
    score = 0.60 if chosen.fuzzy else 0.75 if chosen.labelled else 0.50
    why.append("Found next to an OCR-tolerant label match (e.g. 'nvoice No'); check it." if chosen.fuzzy
               else "Found next to its label." if chosen.labelled else "Matched the field's pattern without a label.")
    if chosen.line.ocr_confidence is not None:
        score *= chosen.line.ocr_confidence
        why.append(f"OCR recognition confidence of the source line: {chosen.line.ocr_confidence:.2f}.")
    status = "EXTRACTED"
    ok = valid(chosen.value) if valid else None
    if ok is True:
        score += 0.10
        why.append("Value has a valid format.")
    elif ok is False:
        score -= 0.35
        why.append("Value does not have a valid format.")
        status = "INVALID_FORMAT"
    distinct = {str(c.value) for c in (labelled or candidates)}
    if len(distinct) > 1:
        score -= 0.25
        why.append(f"Conflicting candidates: {', '.join(sorted(distinct)[:4])}.")
        status = "CONFLICT" if status == "EXTRACTED" else status
    return ExtractedField(value=chosen.value, confidence=round(min(0.99, max(0.05, score)), 2), verification_status=status,
                          reasons=why, source=f"line {chosen.line.index + 1}: {chosen.line.text[:120]}",
                          candidates=sorted(distinct)[:6])


def _vendor(lines: List[_Line]) -> ExtractedField:
    for line in lines[:6]:
        if not HEADER_WORDS.search(line.text) and re.search(r"[A-Za-z]{3}", line.text) and not re.fullmatch(r"[\d\s,.:/₹-]+", line.text):
            cand = _Candidate(line.text, line, False, line.text)
            f = _field([cand], reasons=["Taken from the first non-header line at the top of the document (layout heuristic)."])
            f.confidence = round(max(0.05, min(f.confidence, 0.6)), 2)  # position alone is weak evidence
            below = lines[line.index + 1].text if line.index + 1 < len(lines) else ""
            match = _GSTIN.search(below)
            if match and gstin_valid(match.group(0).upper()):
                f.confidence = round(min(0.75, f.confidence + 0.15), 2)
                f.reasons.append("A valid supplier GSTIN appears directly below it.")
            return f
    return _field([])


def _gstins(lines: List[_Line]) -> Tuple[ExtractedField, ExtractedField]:
    supplier: List[_Candidate] = []
    buyer: List[_Candidate] = []
    in_buyer_block = False
    for line in lines:
        if BUYER_HINT.search(line.text):
            in_buyer_block = True
        for match in _GSTIN.finditer(line.text):
            cand = _Candidate(match.group(0).upper(), line, bool(re.search(r"gstin|gst\s*no", line.text, re.I)), match.group(0))
            (buyer if in_buyer_block or BUYER_HINT.search(line.text) else supplier).append(cand)
    if not supplier and len(buyer) > 1:  # no buyer hint before the first GSTIN: first one is the supplier
        supplier, buyer = buyer[:1], buyer[1:]
    sup_reason = ["Supplier GSTIN: appears before any buyer / bill-to section."]
    buyer = [c for c in buyer if not supplier or c.value != supplier[0].value]
    return (_field(supplier, valid=gstin_valid, reasons=sup_reason),
            _field(buyer, valid=gstin_valid, reasons=["Buyer GSTIN: appears in a bill-to / buyer section."]))


def _line_items(lines: List[_Line]) -> List[InvoiceLineItem]:
    """Conservative: a row is a line item only if quantity × rate equals its amount (±1)."""
    items: List[InvoiceLineItem] = []
    for line in lines:
        match = LINE_ITEM.match(line.text)
        if not match:
            continue
        qty, rate, amount = (_parse_amount(match.group(k)) for k in ("qty", "rate", "amount"))
        if None in (qty, rate, amount) or abs(qty * rate - amount) > 1.0:
            continue
        items.append(InvoiceLineItem(description=match.group("desc").strip(), quantity=qty, unit_price=rate, amount=amount))
    return items


def extract_invoice(ocr_results: List[OCRResult], invoice_id: str, source_document_id: Optional[str] = None) -> InvoiceData:
    text = "\n".join(result.text for result in ocr_results)
    lines = _lines(ocr_results)
    fields: Dict[str, ExtractedField] = {"vendor": _vendor(lines)}
    fields["gstin"], fields["buyer_gstin"] = _gstins(lines)
    fields["invoice_number"] = _field(_labelled(lines, "invoice_number", r"([A-Z0-9][A-Z0-9\-/]{1,30})", lambda v: v.strip("-/").upper() or None))
    date_ok = lambda d: date(1990, 1, 1) <= d <= date(2100, 12, 31)  # noqa: E731
    fields["invoice_date"] = _field(_labelled(lines, "invoice_date", _DATE_VALUE, _parse_date), valid=date_ok)
    fields["due_date"] = _field(_labelled(lines, "due_date", _DATE_VALUE, _parse_date), valid=date_ok)
    for name in MONEY_FIELDS:
        fields[name] = _field(_labelled(lines, name, _AMOUNT, _parse_amount), valid=lambda v: v >= 0)

    values = {name: f.value for name, f in fields.items()}
    if values["total_tax"] is None and any(values[h] is not None for h in ("cgst", "sgst", "igst")):
        values["total_tax"] = round(sum(values[h] or 0 for h in ("cgst", "sgst", "igst")), 2)
        fields["total_tax"] = ExtractedField(value=values["total_tax"], confidence=round(min(fields[h].confidence for h in ("cgst", "sgst", "igst") if values[h] is not None), 2),
                                             verification_status="DERIVED", reasons=["Not printed; computed as CGST + SGST + IGST."])
    if values["subtotal"] is not None and values["total_tax"] is not None and values["total_amount"] is not None:
        agrees = abs(values["subtotal"] + values["total_tax"] - values["total_amount"]) <= 1.0
        for name in ("subtotal", "total_tax", "total_amount"):
            f = fields[name]
            f.confidence = round(min(0.99, max(0.05, f.confidence + (0.10 if agrees else -0.10))), 2)
            f.reasons.append("Subtotal + tax = total holds (±1)." if agrees else "Subtotal + tax ≠ total: at least one amount may be misread.")

    currency = "USD" if "$" in text or re.search(r"\bUSD\b", text, re.I) else "INR"
    return InvoiceData(
        invoice_id=invoice_id, raw_text=text, source_document_id=source_document_id, field_confidence=fields,
        vendor=values["vendor"], invoice_number=values["invoice_number"], invoice_date=values["invoice_date"],
        due_date=values["due_date"], gstin=values["gstin"], buyer_gstin=values["buyer_gstin"],
        subtotal=values["subtotal"], cgst=values["cgst"], sgst=values["sgst"], igst=values["igst"],
        total_tax=values["total_tax"], total_amount=values["total_amount"], currency=currency,
        line_items=_line_items(lines),
    )
