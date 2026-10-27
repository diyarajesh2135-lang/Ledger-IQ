"""Financial consistency and extraction-confidence checks for invoices."""
from datetime import date
from typing import List

from app.models.invoice_schemas import InvoiceData, InvoiceValidationResult, ValidationIssue, ValidationSeverity


def validate_invoice(invoice: InvoiceData, tolerance: float = 1.0) -> InvoiceValidationResult:
    issues: List[ValidationIssue] = []
    checks = {}
    critical = {"vendor": invoice.vendor, "invoice_number": invoice.invoice_number, "invoice_date": invoice.invoice_date, "total_amount": invoice.total_amount}
    for field, value in critical.items():
        if value is None or value == "":
            issues.append(ValidationIssue(field=field, severity=ValidationSeverity.WARNING, message=f"Missing critical field: {field}"))
    for field in ("subtotal", "cgst", "sgst", "igst", "total_tax", "total_amount"):
        value = getattr(invoice, field)
        if value is not None and value < 0:
            issues.append(ValidationIssue(field=field, severity=ValidationSeverity.ERROR, message=f"{field} cannot be negative"))
    if invoice.invoice_date and invoice.invoice_date > date.today():
        issues.append(ValidationIssue(field="invoice_date", severity=ValidationSeverity.ERROR, message="Invoice date is in the future"))
    tax_sum = sum(value or 0 for value in (invoice.cgst, invoice.sgst, invoice.igst))
    if invoice.total_tax is not None:
        checks["tax_calculation"] = abs(tax_sum - invoice.total_tax) <= tolerance
        if not checks["tax_calculation"]:
            issues.append(ValidationIssue(field="total_tax", severity=ValidationSeverity.ERROR, message="CGST/SGST/IGST do not match total tax"))
    if invoice.subtotal is not None and invoice.total_amount is not None and invoice.total_tax is not None:
        difference = round(invoice.subtotal + invoice.total_tax - invoice.total_amount, 2)
        checks["total_calculation"] = abs(difference) <= tolerance
        if not checks["total_calculation"]:
            issues.append(ValidationIssue(field="total_amount", severity=ValidationSeverity.ERROR, message=f"Subtotal plus taxes differs from total by {difference:.2f}"))
    low_confidence = [name for name, field in invoice.field_confidence.items() if field.value is not None and field.confidence < 0.6]
    checks["low_confidence_fields"] = low_confidence
    for field in low_confidence:
        issues.append(ValidationIssue(field=field, severity=ValidationSeverity.WARNING, message="Extracted field has low confidence"))
    status = ValidationSeverity.ERROR if any(i.severity == ValidationSeverity.ERROR for i in issues) else ValidationSeverity.WARNING if issues else ValidationSeverity.PASS
    return InvoiceValidationResult(invoice_id=invoice.invoice_id, status=status, issues=issues, checks=checks)
