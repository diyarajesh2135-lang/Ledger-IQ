"""Convert validated invoice data into the canonical transaction shape."""
from datetime import datetime, time

from app.models.invoice_schemas import InvoiceData, InvoiceTransaction


def invoice_to_transaction(invoice: InvoiceData, row_id: int = 0) -> InvoiceTransaction:
    if invoice.total_amount is None:
        raise ValueError("Invoice total_amount is required to create a transaction")
    transaction_date = datetime.combine(invoice.invoice_date, time.min) if invoice.invoice_date else None
    return InvoiceTransaction(
        row_id=row_id,
        transaction_date=transaction_date,
        description=f"Invoice {invoice.invoice_number or invoice.invoice_id} - {invoice.vendor or 'Unknown vendor'}",
        amount=-abs(invoice.total_amount),
        transaction_type="debit",
        category="Vendor Payment",
        reference_number=invoice.invoice_number,
        currency=invoice.currency,
        source="invoice_ocr",
        invoice_id=invoice.invoice_id,
    )
