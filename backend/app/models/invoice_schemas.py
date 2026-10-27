"""Typed contracts for Phase 3 invoice intelligence."""
from datetime import date, datetime
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class InvoiceStatus(str, Enum):
    UPLOADED = "UPLOADED"
    OCR_COMPLETE = "OCR_COMPLETE"
    EXTRACTED = "EXTRACTED"
    VALIDATED = "VALIDATED"          # validation ran without errors (not the same as human-verified)
    NEEDS_REVIEW = "NEEDS_REVIEW"    # validation errors, missing critical fields, or no readable text
    REVIEWED = "REVIEWED"            # a person corrected/confirmed the fields and validation has no errors


class ValidationSeverity(str, Enum):
    PASS = "PASS"
    WARNING = "WARNING"
    ERROR = "ERROR"


class PaymentStatus(str, Enum):
    PAID = "PAID"
    PARTIAL = "PARTIAL"
    UNPAID = "UNPAID"
    UNKNOWN = "UNKNOWN"


class OCRToken(BaseModel):
    text: str
    confidence: float = Field(ge=0, le=1)
    bounding_box: Optional[List[List[float]]] = None
    page_number: int = 1


class OCRResult(BaseModel):
    text: str = ""
    tokens: List[OCRToken] = Field(default_factory=list)
    page_number: int = 1
    image_width: Optional[int] = None
    image_height: Optional[int] = None
    engine: str = "paddleocr"


class InvoiceLineItem(BaseModel):
    description: str = ""
    quantity: Optional[float] = None
    unit_price: Optional[float] = None
    amount: Optional[float] = None


class ExtractedField(BaseModel):
    """A field value with a heuristic (not calibrated) confidence and the evidence behind it.
    verification_status: EXTRACTED | DERIVED | MISSING | CONFLICT | INVALID_FORMAT | CORRECTED | CONFIRMED."""
    value: Any = None
    confidence: float = Field(default=0.0, ge=0, le=1)
    verification_status: str = "UNVERIFIED"
    reasons: List[str] = Field(default_factory=list)
    source: Optional[str] = None              # where in the text the value came from
    candidates: List[str] = Field(default_factory=list)
    original_value: Any = None                # value as extracted, kept when a reviewer corrects it
    corrected_by: Optional[str] = None
    corrected_at: Optional[str] = None


class InvoiceData(BaseModel):
    invoice_id: str
    vendor: Optional[str] = None
    invoice_number: Optional[str] = None
    invoice_date: Optional[date] = None
    due_date: Optional[date] = None
    gstin: Optional[str] = None               # supplier GSTIN
    buyer_gstin: Optional[str] = None
    subtotal: Optional[float] = None
    cgst: Optional[float] = None
    sgst: Optional[float] = None
    igst: Optional[float] = None
    total_tax: Optional[float] = None
    total_amount: Optional[float] = None
    currency: str = "INR"
    payment_status: Optional[PaymentStatus] = Field(default=None, description="Nullable caller-verified settlement status; not OCR-inferred.")
    paid_amount: Optional[float] = Field(default=None, ge=0, description="Nullable nonnegative amount explicitly verified as paid; not inferred from invoice/candidate similarity.")
    payment_mode: Optional[str] = None
    line_items: List[InvoiceLineItem] = Field(default_factory=list)
    raw_text: str = ""
    field_confidence: Dict[str, ExtractedField] = Field(default_factory=dict)
    source_document_id: Optional[str] = None


class ValidationIssue(BaseModel):
    field: Optional[str] = None
    severity: ValidationSeverity
    message: str
    code: Optional[str] = None                # stable identifier, e.g. V-TOTAL
    fields: List[str] = Field(default_factory=list)


class InvoiceValidationResult(BaseModel):
    invoice_id: str
    status: ValidationSeverity
    issues: List[ValidationIssue] = Field(default_factory=list)
    checks: Dict[str, Any] = Field(default_factory=dict)


class InvoiceTransaction(BaseModel):
    row_id: int
    transaction_date: Optional[datetime] = None
    description: str
    amount: float
    transaction_type: str = "debit"
    category: Optional[str] = None
    account: Optional[str] = None
    balance: Optional[float] = None
    reference_number: Optional[str] = None
    currency: str = "INR"
    source: str = "invoice_ocr"
    invoice_id: str


class ReconciliationSignal(BaseModel):
    name: str
    score: float = Field(ge=0, le=1)
    weight: float = Field(ge=0, le=1)
    detail: str


class ReconciliationResult(BaseModel):
    invoice_id: str
    status: str
    match_score: float = Field(ge=0, le=1)
    matched_transaction: Optional[Dict[str, Any]] = None
    signals: List[ReconciliationSignal] = Field(default_factory=list)
    mismatch_reasons: List[str] = Field(default_factory=list)


class EvidenceState(str, Enum):
    """Caller-attested state of a source after its search/verification."""
    UNKNOWN = "UNKNOWN"
    PRESENT = "PRESENT"
    MISSING = "MISSING"
    CONFLICT = "CONFLICT"


class ReconciliationEvidence(BaseModel):
    """Independent source-evidence states; defaults intentionally remain unknown."""
    transaction_candidate: EvidenceState = Field(default=EvidenceState.UNKNOWN, description="Use PRESENT only after candidate-search/source record verification.")
    bank: EvidenceState = Field(default=EvidenceState.UNKNOWN, description="Use PRESENT only after verifying a linked bank-statement record; candidate presence alone is insufficient.")
    ledger: EvidenceState = Field(default=EvidenceState.UNKNOWN, description="Use PRESENT only after verifying a linked ledger posting; candidate presence alone is insufficient.")


class PaymentContext(BaseModel):
    """Caller-supplied payment facts; omitted values remain unknown."""
    payment_status: Optional[PaymentStatus] = Field(default=None, description="Nullable payment status from a verified payment source; null/UNKNOWN is not settled.")
    paid_amount: Optional[float] = Field(default=None, ge=0, description="Nullable verified paid amount, expressed as a nonnegative magnitude.")


class DuplicateDetectionResult(BaseModel):
    invoice_id: str
    status: str
    duplicate_score: float = Field(ge=0, le=1)
    matched_invoice_id: Optional[str] = None
    signals: List[ReconciliationSignal] = Field(default_factory=list)
    explanation: str


class InvoiceUploadResponse(BaseModel):
    invoice_id: str
    filename: str
    status: InvoiceStatus
    message: str
    validation_status: Optional[str] = None
    text_source: Optional[str] = None
    duplicate: Optional[DuplicateDetectionResult] = None


class InvoiceDetailResponse(BaseModel):
    invoice_id: str
    filename: str
    status: InvoiceStatus
    ocr: Optional[OCRResult] = None
    extracted: Optional[InvoiceData] = None
    validation: Optional[InvoiceValidationResult] = None
    duplicate: Optional[DuplicateDetectionResult] = None
    text_source: Optional[str] = None         # paddleocr | pdf_text_layer
    file_sha256: Optional[str] = None
    uploaded_at: Optional[str] = None
    reviewed_by: Optional[str] = None
    reviewed_at: Optional[str] = None
    history: List[Dict[str, Any]] = Field(default_factory=list)


class InvoiceCorrection(BaseModel):
    """Reviewer corrections: field name → corrected value (null clears it). confirm=True records
    that a person checked the remaining fields as well."""
    fields: Dict[str, Any] = Field(default_factory=dict)
    confirm: bool = False
    note: Optional[str] = Field(default=None, max_length=500)


class InvoiceTransactionResponse(BaseModel):
    invoice_id: str
    transaction: InvoiceTransaction


class InvoiceReconciliationRequest(BaseModel):
    transactions: List[Dict[str, Any]] = Field(default_factory=list)
    evidence: ReconciliationEvidence = Field(
        default_factory=ReconciliationEvidence,
        description="Legacy-compatible caller field. The API does not trust these states; it derives only transaction-candidate presence from a stored dataset and leaves bank/ledger UNKNOWN until source repositories exist.",
    )
    payment_context: Optional[PaymentContext] = Field(default=None, description="Optional verified payment facts for this reconciliation call.")
    source_dataset_id: Optional[str] = Field(default=None, description="Optional ID of a LedgerIQ-uploaded transaction dataset. The API reloads canonical rows from storage rather than trusting caller row contents.")
    candidate_row_ids: List[int] = Field(default_factory=list, description="Optional row IDs to select from source_dataset_id. If omitted, submitted transaction row IDs are used; if neither is supplied, the dataset is searched.")


class InvoiceDuplicateRequest(BaseModel):
    candidates: List[InvoiceData] = Field(default_factory=list)
