"""Invoice intelligence API routes."""
import hashlib
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, List
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Request, UploadFile

from app.config import Settings, get_settings
from app.core.exceptions import AppError, DocumentNotFoundError, FileValidationError, UnsupportedFileTypeError
from app.dependencies import permissions
from app.dependencies.security import enforce_organization, get_current_user
from app.logging_config import get_logger
from app.models.invoice_schemas import (
    DuplicateDetectionResult, ExtractedField, InvoiceCorrection, InvoiceData, InvoiceDetailResponse,
    InvoiceDuplicateRequest, InvoiceReconciliationRequest, InvoiceStatus, InvoiceTransactionResponse,
    InvoiceUploadResponse, InvoiceValidationResult, OCRResult, ReconciliationResult,
)
from app.services import invoice_evidence_service, invoice_store
from app.services.invoice_duplicate_service import check_against_stored, detect_duplicate
from app.services.invoice_extraction_service import extract_invoice
from app.services.invoice_ocr_service import InvoiceOCRService, InvoiceOCRUnavailableError, ocr_status, pdf_text_layer
from app.services.invoice_preprocessing_service import InvoicePreprocessingError, preprocess_document
from app.services.invoice_reconciliation_service import reconcile_invoice
from app.services.invoice_transaction_service import invoice_to_transaction
from app.services.invoice_validation_service import validate_invoice
from app.services.secure_upload_service import validate_content_size, validate_filename

router = APIRouter(prefix="/invoices", tags=["Invoices"])
logger = get_logger(__name__)

# File signatures: the declared extension must match the content.
SIGNATURES = {
    ".pdf": (b"%PDF-",), ".png": (b"\x89PNG\r\n\x1a\n",), ".jpg": (b"\xff\xd8\xff",), ".jpeg": (b"\xff\xd8\xff",),
    ".tiff": (b"II*\x00", b"MM\x00*"), ".bmp": (b"BM",), ".webp": (b"RIFF",),
}
# Fields a reviewer may correct, with the type each value is parsed as.
EDITABLE = {"vendor": str, "invoice_number": str, "gstin": str, "buyer_gstin": str, "currency": str,
            "invoice_date": date, "due_date": date, "subtotal": float, "cgst": float, "sgst": float, "igst": float,
            "total_tax": float, "total_amount": float}


class OCRUnavailableError(AppError):
    status_code = 503


class InvoiceProcessingError(AppError):
    status_code = 422


def _record_or_404(invoice_id: str, settings: Settings, user, request=None):
    try:
        record = invoice_store.get(invoice_id, settings)
    except FileNotFoundError as exc: raise DocumentNotFoundError(f"Invoice '{invoice_id}' was not found", {"invoice_id": invoice_id}) from exc
    if not record.get("organization_id"):
        raise DocumentNotFoundError(f"Invoice '{invoice_id}' was not found", {"invoice_id": invoice_id})
    enforce_organization(record.get("organization_id"), user, request)
    return record


def _org_records(settings: Settings, organization_id: str) -> List[Dict[str, Any]]:
    return [r for r in invoice_store.list_all(settings) if r.get("organization_id") == organization_id]


def _status_for(validation: InvoiceValidationResult, reviewed: bool) -> InvoiceStatus:
    """VALIDATED means the checks ran without errors; only a person makes it REVIEWED."""
    blocking = validation.status.value == "ERROR" or any((i.code or "").startswith("V-REQ-") for i in validation.issues)
    if blocking:
        return InvoiceStatus.NEEDS_REVIEW
    return InvoiceStatus.REVIEWED if reviewed else InvoiceStatus.VALIDATED


def _check_signature(content: bytes, extension: str, filename: str) -> None:
    if not any(content.startswith(sig) for sig in SIGNATURES[extension]) or (extension == ".webp" and content[8:12] != b"WEBP"):
        raise UnsupportedFileTypeError("The file content does not match its extension. Upload a genuine JPG, PNG, TIFF, BMP, WEBP or PDF.", {"filename": filename})


def _read_text(content: bytes, extension: str) -> List[OCRResult]:
    if extension == ".pdf":
        layer = pdf_text_layer(content)
        if layer is not None:
            return layer
    try:
        pages = preprocess_document(content, extension)
    except InvoicePreprocessingError as exc:
        raise InvoiceProcessingError(f"The document could not be prepared for reading: {exc}") from exc
    try:
        return InvoiceOCRService().recognize_document(pages)
    except InvoiceOCRUnavailableError as exc:
        raise OCRUnavailableError("Invoice reading is unavailable on this server: the OCR engine (PaddleOCR) is not installed or failed to load. "
                                  "Digital PDFs can still be read from their text layer.") from exc


@router.get("/ocr-status", summary="Whether image OCR is available on this server")
def get_ocr_status(user=Depends(get_current_user)) -> Dict[str, Any]:
    return ocr_status()


@router.get("", summary="Invoices uploaded by your organisation")
def list_invoices(user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> List[Dict[str, Any]]:
    items = []
    for record in _org_records(settings, user.get("organization_id")):
        extracted = record.get("extracted") or {}
        items.append({
            "invoice_id": record["invoice_id"], "filename": record["filename"], "uploaded_at": record.get("uploaded_at"),
            "vendor": extracted.get("vendor"), "invoice_number": extracted.get("invoice_number"),
            "invoice_date": extracted.get("invoice_date"), "total_amount": extracted.get("total_amount"),
            "currency": extracted.get("currency", "INR"), "validation_status": (record.get("validation") or {}).get("status"),
            "status": record.get("status"), "duplicate_status": (record.get("duplicate") or {}).get("status"),
        })
    return sorted(items, key=lambda i: i.get("uploaded_at") or "", reverse=True)


@router.post("/upload", response_model=InvoiceUploadResponse, status_code=201)
async def upload_invoice(file: UploadFile = File(...), request: Request = None, user=Depends(get_current_user), settings: Settings = Depends(get_settings)):
    permissions.require(user, "data.import", "Your role cannot upload invoices.")
    filename = validate_filename(file.filename or "invoice", request=request, settings=settings)
    extension = Path(filename).suffix.lower()
    if extension not in SIGNATURES:
        raise UnsupportedFileTypeError("Unsupported file type. Upload the invoice as JPG, PNG, TIFF, BMP, WEBP or PDF.", {"filename": filename})
    content = await file.read()
    validate_content_size(content, settings, request=request)
    _check_signature(content, extension, filename)
    invoice_id = uuid4().hex
    digest = hashlib.sha256(content).hexdigest()

    # Read and analyse first: nothing is stored for a document that cannot be processed.
    ocr_results = _read_text(content, extension)
    extracted = extract_invoice(ocr_results, invoice_id)
    validation = validate_invoice(extracted)
    duplicate = check_against_stored(extracted, digest, _org_records(settings, user.get("organization_id")))
    status = _status_for(validation, reviewed=False)
    record = {"invoice_id": invoice_id, "filename": filename, "organization_id": user.get("organization_id"),
              "uploaded_at": datetime.now(timezone.utc).isoformat(), "uploaded_by": user.get("email"), "status": status.value,
              "file_sha256": digest, "file_extension": extension, "text_source": ocr_results[0].engine if ocr_results else None,
              "preprocessing": settings.OCR_PREPROCESSING if ocr_results and ocr_results[0].engine != "pdf_text_layer" else None,
              "ocr": [item.model_dump() for item in ocr_results], "extracted": extracted.model_dump(), "validation": validation.model_dump(),
              "duplicate": duplicate.model_dump(), "history": []}

    # Original first, then the record; if the record cannot be written, remove the original
    # so no file is left without a record and no record points to a missing file.
    original = invoice_store.original_path(invoice_id, extension, settings)
    try:
        invoice_store.atomic_write_bytes(original, content)
        invoice_store.save(record, settings)
    except OSError as exc:
        original.unlink(missing_ok=True)
        logger.error("Invoice %s could not be stored: %s", invoice_id, type(exc).__name__)
        raise InvoiceProcessingError("The invoice could not be stored. Nothing was saved; try again.") from exc

    words = {"VALIDATED": "Text read; fields extracted and checked. Review the fields before relying on them.",
             "NEEDS_REVIEW": "Text read, but some fields are missing or fail validation. Review and correct them."}
    message = words.get(status.value, "Invoice processed.")
    if not "".join(r.text for r in ocr_results).strip():
        message = "No text could be read from this document. Enter the fields manually or upload a clearer copy."
    if duplicate.status in ("EXACT_DUPLICATE", "POSSIBLE_DUPLICATE"):
        message += f" Possible duplicate of {duplicate.matched_invoice_id}."
    return InvoiceUploadResponse(invoice_id=invoice_id, filename=filename, status=status, message=message,
                                 validation_status=validation.status.value, text_source=record["text_source"], duplicate=duplicate)


def _detail(record: Dict[str, Any]) -> InvoiceDetailResponse:
    ocr = record.get("ocr", [])
    combined_ocr = OCRResult(text="\n".join(item.get("text", "") for item in ocr), tokens=[token for item in ocr for token in item.get("tokens", [])],
                             engine=(ocr[0].get("engine") if ocr else "paddleocr")) if ocr else None
    return InvoiceDetailResponse(invoice_id=record["invoice_id"], filename=record["filename"], status=record["status"], ocr=combined_ocr,
                                 extracted=record.get("extracted"), validation=record.get("validation"), duplicate=record.get("duplicate"),
                                 text_source=record.get("text_source"), file_sha256=record.get("file_sha256"), uploaded_at=record.get("uploaded_at"),
                                 reviewed_by=record.get("reviewed_by"), reviewed_at=record.get("reviewed_at"), history=record.get("history", []))


@router.get("/{invoice_id}", response_model=InvoiceDetailResponse)
def get_invoice(invoice_id: str, settings: Settings = Depends(get_settings), user=Depends(get_current_user), request: Request = None):
    return _detail(_record_or_404(invoice_id, settings, user, request))


def _parse(name: str, value: Any) -> Any:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    kind = EDITABLE[name]
    try:
        if kind is float:
            number = float(str(value).replace(",", "").replace("₹", "").strip())
            if number != number or number in (float("inf"), float("-inf")):
                raise ValueError
            return round(number, 2)
        if kind is date:
            return date.fromisoformat(str(value)[:10])
        text = str(value).strip()
        return text.upper() if name in ("gstin", "buyer_gstin", "currency") else text
    except ValueError as exc:
        raise FileValidationError(f"'{value}' is not a valid value for {name}.", {"field": name}) from exc


@router.patch("/{invoice_id}", response_model=InvoiceDetailResponse, summary="Correct extracted fields (originals are kept) and re-validate")
def correct_invoice(invoice_id: str, body: InvoiceCorrection, settings: Settings = Depends(get_settings), user=Depends(get_current_user), request: Request = None):
    permissions.require(user, "data.import", "Your role cannot correct invoices.")
    record = _record_or_404(invoice_id, settings, user, request)
    unknown = sorted(set(body.fields) - set(EDITABLE))
    if unknown:
        raise FileValidationError(f"These fields cannot be edited: {', '.join(unknown)}.", {"fields": unknown})
    data = dict(record["extracted"])
    confidence = {k: ExtractedField(**v) for k, v in (data.get("field_confidence") or {}).items()}
    now = datetime.now(timezone.utc).isoformat()
    changes = []
    for name, raw in body.fields.items():
        value = _parse(name, raw)
        before = data.get(name)
        if str(before) == str(value):
            continue
        f = confidence.get(name) or ExtractedField()
        confidence[name] = ExtractedField(value=value, confidence=1.0 if value is not None else 0.0,
                                          verification_status="CORRECTED" if value is not None else "MISSING",
                                          reasons=[f"Corrected by {user.get('email')}."], source="reviewer",
                                          candidates=f.candidates, original_value=f.original_value if f.original_value is not None else before,
                                          corrected_by=user.get("email"), corrected_at=now)
        data[name] = value
        changes.append({"field": name, "from": before if not isinstance(before, date) else before.isoformat(), "to": value if not isinstance(value, date) else value.isoformat()})
    if body.confirm:
        for name, f in confidence.items():
            if f.value is not None and f.verification_status not in ("CORRECTED",):
                f.verification_status = "CONFIRMED"
    data["field_confidence"] = {k: v.model_dump() for k, v in confidence.items()}
    invoice = InvoiceData(**data)
    validation = validate_invoice(invoice)
    duplicate = check_against_stored(invoice, record.get("file_sha256"), _org_records(settings, user.get("organization_id")))
    reviewed = body.confirm or bool(record.get("reviewed_at"))
    record.update({"extracted": invoice.model_dump(), "validation": validation.model_dump(), "duplicate": duplicate.model_dump(),
                   "status": _status_for(validation, reviewed).value})
    if body.confirm:
        record.update({"reviewed_by": user.get("email"), "reviewed_at": now})
    record.setdefault("history", []).append({"at": now, "by": user.get("email"), "changes": changes, "confirmed": body.confirm,
                                             "note": body.note, "validation_status": validation.status.value})
    invoice_store.save(record, settings)
    return _detail(record)


@router.post("/{invoice_id}/validate", response_model=InvoiceValidationResult)
def validate_endpoint(invoice_id: str, settings: Settings = Depends(get_settings), user=Depends(get_current_user), request: Request = None):
    permissions.require(user, "data.import", "Your role cannot re-validate invoices.")
    record = _record_or_404(invoice_id, settings, user, request)
    result = validate_invoice(InvoiceData(**record["extracted"]))
    record["validation"] = result.model_dump()
    record["status"] = _status_for(result, bool(record.get("reviewed_at"))).value
    invoice_store.save(record, settings)
    return result


@router.post("/{invoice_id}/transaction", response_model=InvoiceTransactionResponse)
def transaction_endpoint(invoice_id: str, settings: Settings = Depends(get_settings), user=Depends(get_current_user), request: Request = None):
    record = _record_or_404(invoice_id, settings, user, request)
    transaction = invoice_to_transaction(InvoiceData(**record["extracted"]), row_id=0)
    return InvoiceTransactionResponse(invoice_id=invoice_id, transaction=transaction)


@router.post("/{invoice_id}/reconcile", response_model=ReconciliationResult)
def reconcile_endpoint(invoice_id: str, request: InvoiceReconciliationRequest, settings: Settings = Depends(get_settings), user=Depends(get_current_user), http_request: Request = None):
    record = _record_or_404(invoice_id, settings, user, http_request)
    invoice_data = dict(record["extracted"])
    if request.payment_context is not None:
        invoice_data.update(request.payment_context.model_dump())
    candidates, verified_evidence = invoice_evidence_service.resolve_reconciliation_candidates(
        request, settings, user=user, http_request=http_request
    )
    return reconcile_invoice(InvoiceData(**invoice_data), candidates, evidence=verified_evidence)


@router.post("/{invoice_id}/duplicate-check", response_model=DuplicateDetectionResult)
def duplicate_endpoint(invoice_id: str, request: InvoiceDuplicateRequest, settings: Settings = Depends(get_settings), user=Depends(get_current_user), http_request: Request = None):
    """With candidates: compare against them (legacy behaviour). Without: compare against the
    organisation's stored invoices, including an exact file-hash check."""
    record = _record_or_404(invoice_id, settings, user, http_request)
    invoice = InvoiceData(**record["extracted"])
    if request.candidates:
        return detect_duplicate(invoice, request.candidates)
    return check_against_stored(invoice, record.get("file_sha256"), _org_records(settings, user.get("organization_id")))
