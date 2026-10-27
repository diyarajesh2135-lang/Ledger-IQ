"""Possible-duplicate detection using exact and similarity signals."""
from typing import List, Optional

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


def detect_duplicate(invoice: InvoiceData, candidates: List[InvoiceData], ocr_similarity: Optional[float] = None) -> DuplicateDetectionResult:
    best = None
    for candidate in candidates:
        number = 1.0 if invoice.invoice_number and invoice.invoice_number == candidate.invoice_number else 0.0
        vendor = ratio((invoice.vendor or "").lower(), (candidate.vendor or "").lower()) / 100 if invoice.vendor and candidate.vendor else 0.0
        amount = 1.0 if invoice.total_amount is not None and invoice.total_amount == candidate.total_amount else 0.0
        date_score = 1.0 if invoice.invoice_date and invoice.invoice_date == candidate.invoice_date else 0.0
        text_score = ocr_similarity if ocr_similarity is not None else ratio(invoice.raw_text.lower(), candidate.raw_text.lower()) / 100 if invoice.raw_text and candidate.raw_text else 0.0
        score = number * .35 + vendor * .25 + amount * .25 + date_score * .1 + text_score * .05
        signals = [ReconciliationSignal(name="invoice_number", score=number, weight=.35, detail="Exact invoice number match"), ReconciliationSignal(name="vendor", score=vendor, weight=.25, detail="Fuzzy vendor similarity"), ReconciliationSignal(name="amount", score=amount, weight=.25, detail="Exact total amount match"), ReconciliationSignal(name="date", score=date_score, weight=.1, detail="Invoice date match"), ReconciliationSignal(name="ocr_text", score=text_score, weight=.05, detail="OCR text similarity")]
        if best is None or score > best[0]: best = (score, candidate, signals)
    if best is None:
        return DuplicateDetectionResult(invoice_id=invoice.invoice_id, status="NO_MATCH", duplicate_score=0, explanation="No candidate invoices supplied")
    score, candidate, signals = best
    near_duplicate = vendor >= .6 and date_score >= .8 and text_score >= .8
    status = "POSSIBLE_DUPLICATE" if score >= .75 else "REQUIRES_REVIEW" if score >= .5 or near_duplicate else "NOT_DUPLICATE"
    explanation = "; ".join(f"{s.name}={s.score:.0%}" for s in signals if s.score > 0) or "No strong duplicate signals"
    return DuplicateDetectionResult(invoice_id=invoice.invoice_id, status=status, duplicate_score=round(score, 4), matched_invoice_id=candidate.invoice_id, signals=signals, explanation=explanation)
