"""Deterministic invoice-to-transaction reconciliation with conservative acceptance.

The selected candidate's identity score is not a final accounting decision. The
existing response contract is preserved: MATCHED is an automatic candidate
acceptance, POSSIBLE_MATCH retains a supported candidate for human review,
MISMATCH means no sufficiently supported identity candidate, and NO_MATCH means
no candidate records were supplied. Reason strings are stable diagnostic codes.

The ₹1.00 amount tolerance is an application-level rounding allowance, not a
tax/statutory rule. The default date window is seven calendar days. Payment
status/amount are nullable caller-supplied facts and are not inferred by OCR,
invoice value, or transaction similarity. InvoiceData has no invoice_type/
credit-note field or payment-reference field; transaction references are
treated only as positive evidence when they exactly equal an invoice number,
never as a conflict merely because the strings differ.
"""
from datetime import date, datetime
import math
import re
from typing import Any, Dict, List, Optional, Tuple

from rapidfuzz.fuzz import token_set_ratio

from app.models.invoice_schemas import (
    EvidenceState,
    InvoiceData,
    PaymentStatus,
    ReconciliationEvidence,
    ReconciliationResult,
    ReconciliationSignal,
)

AMOUNT_ABSOLUTE_TOLERANCE = 1.00
MIN_VENDOR_SUPPORT = 0.65
AMBIGUITY_SCORE_GAP = 0.05
_MATCHING_REFERENCE_FIELDS = ("invoice_number", "payment_reference")
_SPECIAL_TRANSACTION_CONTEXT = re.compile(r"\b(refund|reversal|reversed|chargeback|credit note)\b", re.I)


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _normalized_reference(value: Any) -> str:
    return re.sub(r"[^A-Z0-9]", "", _text(value).upper())


def _number(value: Any) -> Optional[float]:
    try:
        parsed = float(value)
        return parsed if math.isfinite(parsed) else None
    except (TypeError, ValueError, OverflowError):
        return None


def _date_value(value: Any) -> Optional[date]:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str) and value.strip():
        try:
            return date.fromisoformat(value.strip()[:10])
        except ValueError:
            return None
    return None


def _vendor_score(invoice: InvoiceData, transaction: Dict[str, Any]) -> Optional[float]:
    invoice_vendor = _text(invoice.vendor)
    transaction_vendor = _text(transaction.get("vendor")) or _text(transaction.get("counterparty"))
    if not transaction_vendor:
        transaction_vendor = _text(transaction.get("description"))
    if not invoice_vendor or not transaction_vendor:
        return None
    # Token-set similarity tolerates statement prefixes such as "Vendor payment"
    # while still comparing the actual supplier words.
    return token_set_ratio(invoice_vendor.casefold(), transaction_vendor.casefold()) / 100.0


def _reference_match(invoice: InvoiceData, transaction: Dict[str, Any]) -> bool:
    invoice_number = _normalized_reference(invoice.invoice_number)
    if not invoice_number:
        return False
    candidates = [transaction.get("invoice_number"), transaction.get("payment_reference"), transaction.get("reference_number")]
    return any(_normalized_reference(value) == invoice_number for value in candidates if _text(value))


def _reference_conflict(invoice: InvoiceData, transaction: Dict[str, Any]) -> bool:
    invoice_number = _normalized_reference(invoice.invoice_number)
    transaction_invoice_number = _normalized_reference(transaction.get("invoice_number"))
    return bool(invoice_number and transaction_invoice_number and invoice_number != transaction_invoice_number)


def _candidate_evidence(
    invoice: InvoiceData,
    transaction: Dict[str, Any],
    date_window_days: int,
) -> Dict[str, Any]:
    invoice_amount = _number(invoice.total_amount)
    transaction_amount = _number(transaction.get("amount"))
    amount_difference = None
    amount_score = 0.0
    amount_agrees = False
    if invoice_amount is not None and transaction_amount is not None:
        amount_difference = abs(abs(invoice_amount) - abs(transaction_amount))
        amount_agrees = amount_difference <= AMOUNT_ABSOLUTE_TOLERANCE
        if amount_agrees:
            amount_score = 1.0
        else:
            scale = max(abs(invoice_amount) * 0.05, 50.0)
            amount_score = 0.40 * max(0.0, 1.0 - amount_difference / scale)

    vendor = _vendor_score(invoice, transaction)
    invoice_date = _date_value(invoice.invoice_date)
    transaction_date = _date_value(transaction.get("transaction_date"))
    date_difference = None
    date_score = 0.0
    date_agrees = False
    if invoice_date is not None and transaction_date is not None:
        date_difference = abs((transaction_date - invoice_date).days)
        date_agrees = date_difference <= max(0, int(date_window_days))
        if date_agrees:
            denom = max(1, int(date_window_days) + 1)
            date_score = max(0.0, 1.0 - date_difference / denom)

    currency = _text(transaction.get("currency")).upper()
    invoice_currency = _text(invoice.currency).upper()
    currency_known = bool(currency and invoice_currency)
    currency_agrees = not currency_known or currency == invoice_currency
    currency_score = 1.0 if currency_known and currency_agrees else 0.5 if not currency_known else 0.0

    reference = _reference_match(invoice, transaction)
    reference_conflict = _reference_conflict(invoice, transaction)
    txn_type = _text(transaction.get("transaction_type")).casefold()
    direction_consistent = True
    if transaction_amount is not None and txn_type in {"debit", "credit"}:
        direction_consistent = not (
            (txn_type == "debit" and transaction_amount > 0)
            or (txn_type == "credit" and transaction_amount < 0)
        )
    type_score = 0.0 if not direction_consistent else 1.0 if txn_type in {"debit", "credit"} else 0.5

    # Fixed weights keep scores comparable across candidates. Missing evidence
    # contributes zero (except absent currency, which is neutral at 0.5), never
    # positive agreement. This score ranks candidates; it is not a confidence.
    score = (
        0.38 * (vendor or 0.0)
        + 0.30 * amount_score
        + 0.17 * date_score
        + 0.10 * float(reference)
        + 0.03 * currency_score
        + 0.02 * type_score
    )
    description = _text(transaction.get("description"))
    special_context = bool(_SPECIAL_TRANSACTION_CONTEXT.search(description))
    credit_note_context_unavailable = invoice_amount is not None and invoice_amount < 0
    return {
        "score": max(0.0, min(1.0, score)),
        "amount": amount_score,
        "amount_difference": amount_difference,
        "amount_agrees": amount_agrees,
        "vendor": vendor,
        "date": date_score,
        "date_difference": date_difference,
        "date_agrees": date_agrees,
        "reference": reference,
        "reference_conflict": reference_conflict,
        "currency": currency_score,
        "currency_known": currency_known,
        "currency_agrees": currency_agrees,
        "transaction_type": type_score,
        "direction_consistent": direction_consistent,
        "special_context": special_context,
        "credit_note_context_unavailable": credit_note_context_unavailable,
    }


def _stable_candidate_key(transaction: Dict[str, Any]) -> Tuple[str, str, str, str]:
    row_id = transaction.get("row_id")
    if isinstance(row_id, (int, float)) or (isinstance(row_id, str) and row_id.isdigit()):
        stable_row = f"0:{int(row_id):020d}"
    else:
        stable_row = f"1:{_text(row_id)}"
    return (
        stable_row,
        _text(transaction.get("reference_number")).casefold(),
        _text(transaction.get("transaction_date")),
        _text(transaction.get("description")).casefold(),
    )


def _signals(evidence: Dict[str, Any], date_window_days: int) -> List[ReconciliationSignal]:
    amount_detail = (
        f"Absolute INR magnitude difference ₹{evidence['amount_difference']:.2f}; "
        f"₹{AMOUNT_ABSOLUTE_TOLERANCE:.2f} application tolerance"
        if evidence["amount_difference"] is not None
        else "Invoice or transaction amount unavailable; no amount agreement inferred"
    )
    date_detail = (
        f"Date difference {evidence['date_difference']} day(s); supported window {date_window_days} day(s)"
        if evidence["date_difference"] is not None
        else "Invoice or transaction date unavailable; no date agreement inferred"
    )
    return [
        ReconciliationSignal(name="amount", score=evidence["amount"], weight=0.30, detail=amount_detail),
        ReconciliationSignal(name="vendor", score=evidence["vendor"] or 0.0, weight=0.38, detail="Supplier-token similarity against transaction vendor/counterparty/narration; evidence only"),
        ReconciliationSignal(name="date", score=evidence["date"], weight=0.17, detail=date_detail),
        ReconciliationSignal(name="reference", score=float(evidence["reference"]), weight=0.10, detail="Exact normalized invoice-number equality only; differing reference namespaces are not treated as conflicts"),
        ReconciliationSignal(name="currency", score=evidence["currency"], weight=0.03, detail="Currency equality when supplied; missing currency is unknown, not agreement"),
        ReconciliationSignal(name="transaction_type", score=evidence["transaction_type"], weight=0.02, detail="Checks internal debit/credit sign consistency only; invoice type is not present in InvoiceData"),
    ]


def _source_reasons(evidence: ReconciliationEvidence) -> List[str]:
    reasons = []
    for field, prefix in (
        ("transaction_candidate", "TRANSACTION_CANDIDATE"),
        ("bank", "BANK_EVIDENCE"),
        ("ledger", "LEDGER_EVIDENCE"),
    ):
        state = getattr(evidence, field)
        if state == EvidenceState.MISSING:
            reasons.append(f"{prefix}_MISSING")
        elif state == EvidenceState.CONFLICT:
            reasons.append(f"{prefix}_CONFLICT")
        elif state == EvidenceState.UNKNOWN:
            reasons.append(f"{prefix}_UNKNOWN")
    return reasons


def _payment_assessment(invoice: InvoiceData) -> Tuple[bool, List[str]]:
    """Require explicit settlement facts; never infer status from amount similarity."""
    status = invoice.payment_status.value if isinstance(invoice.payment_status, PaymentStatus) else invoice.payment_status
    paid_amount = _number(invoice.paid_amount)
    invoice_amount = _number(invoice.total_amount)

    if status in (None, PaymentStatus.UNKNOWN.value):
        return False, ["PAYMENT_STATUS_UNKNOWN"]
    if status == PaymentStatus.PAID.value:
        if paid_amount is None:
            return False, ["PAID_AMOUNT_UNKNOWN"]
        if invoice_amount is None:
            return False, ["PAID_AMOUNT_UNVERIFIABLE"]
        if abs(paid_amount - abs(invoice_amount)) > AMOUNT_ABSOLUTE_TOLERANCE:
            return False, ["PAYMENT_STATUS_CONFLICT"]
        return True, []
    if status == PaymentStatus.PARTIAL.value:
        reasons = ["PARTIAL_PAYMENT_REVIEW", "MULTIPLE_PAYMENTS_UNSUPPORTED"]
        if paid_amount is None:
            reasons.append("PAID_AMOUNT_UNKNOWN")
        elif paid_amount <= 0 or (invoice_amount is not None and paid_amount >= abs(invoice_amount) - AMOUNT_ABSOLUTE_TOLERANCE):
            reasons.append("PAYMENT_STATUS_CONFLICT")
        return False, reasons
    if status == PaymentStatus.UNPAID.value:
        reasons = ["PAYMENT_STATUS_UNPAID"]
        if paid_amount is not None and paid_amount > AMOUNT_ABSOLUTE_TOLERANCE:
            reasons.append("PAYMENT_STATUS_CONFLICT")
        return False, reasons
    return False, ["PAYMENT_STATUS_UNKNOWN"]


def reconcile_invoice(
    invoice: InvoiceData,
    transactions: List[Dict[str, Any]],
    date_window_days: int = 7,
    evidence: Optional[ReconciliationEvidence] = None,
) -> ReconciliationResult:
    """Select the best supported candidate and decide whether it can be accepted.

    The existing call syntax and public response fields remain compatible; the
    appended evidence argument is optional. If omitted, source states default to
    UNKNOWN, so a likely identity remains POSSIBLE_MATCH rather than being
    silently accepted. Confirmed acceptance also requires explicit PAID status
    and paid_amount equal to the invoice total within the application tolerance.
    Partial settlements are never aggregated; they remain review-required.
    """
    source_evidence = evidence or ReconciliationEvidence()
    payment_confirmed, payment_reasons = _payment_assessment(invoice)
    source_reasons = _source_reasons(source_evidence)
    if not transactions:
        if source_evidence.transaction_candidate == EvidenceState.PRESENT:
            source_reasons.append("TRANSACTION_CANDIDATE_CONFLICT")
        return ReconciliationResult(
            invoice_id=invoice.invoice_id,
            status="NO_MATCH",
            match_score=0.0,
            mismatch_reasons=list(dict.fromkeys(["NO_SUPPORTED_CANDIDATE", *source_reasons])),
        )

    valid = []
    for transaction in transactions:
        amount = _number(transaction.get("amount"))
        if amount is None:
            continue
        evidence = _candidate_evidence(invoice, transaction, date_window_days)
        valid.append((evidence["score"], _stable_candidate_key(transaction), transaction, evidence))

    if not valid:
        return ReconciliationResult(
            invoice_id=invoice.invoice_id,
            status="MISMATCH",
            match_score=0.0,
            mismatch_reasons=list(dict.fromkeys(["MISSING_REQUIRED_FIELD", "NO_SUPPORTED_CANDIDATE", *source_reasons])),
        )

    # Candidate order does not affect selection. Independent vendor/reference
    # identity evidence outranks amount/date-only lookalikes; exact score ties
    # break by stable row/reference/date/description keys.
    valid.sort(key=lambda item: (
        0 if (item[3]["reference"] or (item[3]["vendor"] is not None and item[3]["vendor"] >= MIN_VENDOR_SUPPORT)) else 1,
        -item[0],
        item[1],
    ))
    score, _, selected, evidence = valid[0]
    vendor_supported = evidence["vendor"] is not None and evidence["vendor"] >= MIN_VENDOR_SUPPORT
    identity_supported = vendor_supported or evidence["reference"]

    reasons: List[str] = [*source_reasons, *payment_reasons]
    if source_evidence.transaction_candidate == EvidenceState.MISSING:
        reasons.append("TRANSACTION_CANDIDATE_CONFLICT")
    if invoice.total_amount is None:
        reasons.append("MISSING_REQUIRED_FIELD")
    elif evidence["amount_difference"] is None:
        reasons.append("MISSING_REQUIRED_FIELD")
    elif not evidence["amount_agrees"]:
        reasons.append("AMOUNT_MISMATCH")

    if invoice.invoice_date is None or _date_value(selected.get("transaction_date")) is None:
        reasons.append("MISSING_REQUIRED_FIELD")
    elif not evidence["date_agrees"]:
        reasons.append("DATE_OUTSIDE_WINDOW")
    elif evidence["date_difference"] > 0:
        reasons.append("DATE_WITHIN_TOLERANCE")

    if not _text(invoice.vendor):
        reasons.append("MISSING_REQUIRED_FIELD")
    elif evidence["vendor"] is not None and evidence["vendor"] < MIN_VENDOR_SUPPORT:
        reasons.append("VENDOR_CONFLICT")
    elif vendor_supported:
        reasons.append("VENDOR_MATCH")

    if evidence["reference"]:
        reasons.append("REFERENCE_MATCH")
    if evidence["reference_conflict"]:
        reasons.append("REFERENCE_CONFLICT")
    if not evidence["currency_known"]:
        reasons.append("MISSING_CURRENCY_FIELD")
    elif not evidence["currency_agrees"]:
        reasons.append("CURRENCY_MISMATCH")
    if not evidence["direction_consistent"]:
        reasons.append("TRANSACTION_DIRECTION_MISMATCH")
    if evidence["special_context"]:
        reasons.append("SPECIAL_TRANSACTION_REVIEW")
    if evidence["credit_note_context_unavailable"]:
        reasons.append("CREDIT_NOTE_CONTEXT_UNAVAILABLE")
    if not identity_supported:
        reasons.append("NO_SUPPORTED_CANDIDATE")

    plausible = []
    for candidate_score, _, candidate, candidate_evidence in valid[1:]:
        candidate_vendor_supported = candidate_evidence["vendor"] is not None and candidate_evidence["vendor"] >= MIN_VENDOR_SUPPORT
        candidate_identity_supported = candidate_vendor_supported or candidate_evidence["reference"]
        if candidate_identity_supported and score - candidate_score <= AMBIGUITY_SCORE_GAP:
            plausible.append(candidate)
    ambiguous = bool(plausible)
    if ambiguous:
        reasons.append("AMBIGUOUS_CANDIDATES")

    missing_critical = (
        invoice.total_amount is None
        or evidence["amount_difference"] is None
        or invoice.invoice_date is None
        or _date_value(selected.get("transaction_date")) is None
        or not _text(invoice.vendor)
    )
    can_automatically_match = (
        identity_supported
        and vendor_supported
        and not missing_critical
        and evidence["amount_agrees"]
        and evidence["date_agrees"]
        and evidence["currency_agrees"]
        and evidence["currency_known"]
        and evidence["direction_consistent"]
        and not evidence["reference_conflict"]
        and not evidence["special_context"]
        and not evidence["credit_note_context_unavailable"]
        and payment_confirmed
        and not ambiguous
        and source_evidence.transaction_candidate == EvidenceState.PRESENT
        and source_evidence.bank == EvidenceState.PRESENT
        and source_evidence.ledger == EvidenceState.PRESENT
    )

    if can_automatically_match:
        status = "MATCHED"
    elif identity_supported:
        status = "POSSIBLE_MATCH"
    else:
        status = "MISMATCH"

    # Deterministic de-duplication preserves the order in which evidence was
    # assembled, while reason values stay machine-readable and non-fraudulent.
    reasons = list(dict.fromkeys(reasons))
    return ReconciliationResult(
        invoice_id=invoice.invoice_id,
        status=status,
        match_score=round(max(0.0, min(1.0, score)), 4),
        matched_transaction=selected if status in {"MATCHED", "POSSIBLE_MATCH"} else None,
        signals=_signals(evidence, date_window_days),
        mismatch_reasons=reasons,
    )
