"""Deterministic consistency checks for invoices.

Every issue has a stable code, a severity (ERROR blocks acceptance; WARNING needs a look),
the fields involved and a plain explanation. Passing these checks means the numbers are
internally consistent; it is not proof that the invoice is genuine or GST-compliant.
"""
import math
from datetime import date
from typing import List, Optional

from app.models.invoice_schemas import InvoiceData, InvoiceValidationResult, ValidationIssue, ValidationSeverity

CRITICAL_FIELDS = ("vendor", "invoice_number", "invoice_date", "total_amount")
MONEY_FIELDS = ("subtotal", "cgst", "sgst", "igst", "total_tax", "total_amount")
LOW_CONFIDENCE = 0.6
NOTE = "Consistency checks only: passing them does not establish GST compliance or that the invoice is genuine."


def _issue(code: str, severity: ValidationSeverity, message: str, *fields: str) -> ValidationIssue:
    return ValidationIssue(code=code, field=fields[0] if fields else None, fields=list(fields), severity=severity, message=message)


def _gstin_valid(value: str) -> bool:
    from app.gst.recon import gstin_valid
    return gstin_valid(value)


def validate_invoice(invoice: InvoiceData, tolerance: float = 1.0, today: Optional[date] = None) -> InvoiceValidationResult:
    today = today or date.today()
    issues: List[ValidationIssue] = []
    checks = {"note": NOTE}
    E, W = ValidationSeverity.ERROR, ValidationSeverity.WARNING

    if not (invoice.raw_text or "").strip() and not any(f.verification_status in ("CORRECTED", "CONFIRMED") for f in invoice.field_confidence.values()):
        issues.append(_issue("V-TEXT-EMPTY", E, "No text could be read from the document; enter the fields manually or upload a clearer copy."))
    for field in CRITICAL_FIELDS:
        value = getattr(invoice, field)
        if value is None or value == "":
            issues.append(_issue(f"V-REQ-{field.upper()}", W, f"Missing critical field: {field}", field))

    for field in MONEY_FIELDS:
        value = getattr(invoice, field)
        if value is None:
            continue
        if not math.isfinite(value):
            issues.append(_issue("V-NUM-NONFINITE", E, f"{field} is not a finite number", field))
        elif value < 0:
            issues.append(_issue("V-NUM-NEGATIVE", E, f"{field} cannot be negative", field))

    if invoice.invoice_date and invoice.invoice_date > today:
        issues.append(_issue("V-DATE-FUTURE", E, "Invoice date is in the future", "invoice_date"))
    if invoice.invoice_date and invoice.due_date and invoice.due_date < invoice.invoice_date:
        issues.append(_issue("V-DATE-DUE", E, "Due date is before the invoice date", "due_date", "invoice_date"))

    for field in ("gstin", "buyer_gstin"):
        value = getattr(invoice, field)
        if value and not _gstin_valid(value):
            issues.append(_issue("V-GSTIN", E, f"{'Supplier' if field == 'gstin' else 'Buyer'} GSTIN {value} fails the format or check-digit test", field))

    cgst, sgst, igst = invoice.cgst, invoice.sgst, invoice.igst
    tax_sum = sum(v or 0 for v in (cgst, sgst, igst))
    if invoice.total_tax is not None:
        checks["tax_calculation"] = abs(tax_sum - invoice.total_tax) <= tolerance
        if not checks["tax_calculation"]:
            issues.append(_issue("V-TAX-SUM", E, "CGST/SGST/IGST do not match total tax", "total_tax", "cgst", "sgst", "igst"))
    if invoice.subtotal is not None and invoice.total_amount is not None and invoice.total_tax is not None:
        difference = round(invoice.subtotal + invoice.total_tax - invoice.total_amount, 2)
        checks["total_calculation"] = abs(difference) <= tolerance
        if not checks["total_calculation"]:
            issues.append(_issue("V-TOTAL", E, f"Subtotal plus taxes differs from total by {difference:.2f}", "total_amount", "subtotal", "total_tax"))

    # Tax structure: intra-state supplies carry CGST + SGST (equal); inter-state carry IGST.
    if (igst or 0) > 0 and ((cgst or 0) > 0 or (sgst or 0) > 0):
        issues.append(_issue("V-TAX-MIXED", W, "Both IGST and CGST/SGST are charged; an invoice normally carries one or the other", "igst", "cgst", "sgst"))
    if (cgst is None) != (sgst is None) and not (igst or 0) > 0:
        issues.append(_issue("V-TAX-PAIR", W, "Only one of CGST/SGST was found; intra-state invoices carry both", "cgst", "sgst"))
    elif cgst is not None and sgst is not None and abs(cgst - sgst) > tolerance:
        issues.append(_issue("V-TAX-UNEQUAL", W, "CGST and SGST differ; they are normally equal", "cgst", "sgst"))
    if invoice.gstin and invoice.buyer_gstin and _gstin_valid(invoice.gstin) and _gstin_valid(invoice.buyer_gstin):
        same_state = invoice.gstin[:2] == invoice.buyer_gstin[:2]
        if same_state and (igst or 0) > 0:
            issues.append(_issue("V-TAX-STATE", W, "Supplier and buyer are in the same state but IGST is charged (check the place of supply)", "igst", "gstin", "buyer_gstin"))
        elif not same_state and ((cgst or 0) > 0 or (sgst or 0) > 0):
            issues.append(_issue("V-TAX-STATE", W, "Supplier and buyer are in different states but CGST/SGST is charged (check the place of supply)", "cgst", "gstin", "buyer_gstin"))

    if invoice.line_items:
        lines_total = round(sum(item.amount or 0 for item in invoice.line_items), 2)
        base = invoice.subtotal if invoice.subtotal is not None else invoice.total_amount
        checks["line_items_total"] = lines_total
        if base is not None and abs(lines_total - base) > tolerance:
            issues.append(_issue("V-LINES", W, f"Line items add up to {lines_total:.2f}, not the {'subtotal' if invoice.subtotal is not None else 'total'} {base:.2f} (some rows may not have been read)", "line_items"))

    low_confidence = [name for name, f in invoice.field_confidence.items() if f.value is not None and f.confidence < LOW_CONFIDENCE
                      and f.verification_status not in ("CORRECTED", "CONFIRMED")]
    checks["low_confidence_fields"] = low_confidence
    for field in low_confidence:
        issues.append(_issue("V-CONF-LOW", W, "Extracted field has low confidence: " + "; ".join(invoice.field_confidence[field].reasons[-2:] or ["check it against the document"]), field))
    for name, f in invoice.field_confidence.items():
        if f.verification_status == "CONFLICT":
            issues.append(_issue("V-CONFLICT", W, f"Several different values were found for {name}: {', '.join(f.candidates)}", name))

    status = E if any(i.severity == E for i in issues) else W if issues else ValidationSeverity.PASS
    return InvoiceValidationResult(invoice_id=invoice.invoice_id, status=status, issues=issues, checks=checks)
