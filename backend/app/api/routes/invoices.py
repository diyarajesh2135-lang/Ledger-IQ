"""Invoice intelligence API routes."""
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Request, UploadFile

from app.config import Settings, get_settings
from app.core.exceptions import AppError, DocumentNotFoundError, UnsupportedFileTypeError
from app.models.invoice_schemas import (
    DuplicateDetectionResult, InvoiceData, InvoiceDetailResponse, InvoiceDuplicateRequest,
    InvoiceReconciliationRequest, InvoiceStatus, InvoiceTransactionResponse,
    InvoiceUploadResponse, InvoiceValidationResult, OCRResult, ReconciliationResult,
)
from app.services import invoice_evidence_service, invoice_store
from app.services.invoice_duplicate_service import detect_duplicate
from app.services.invoice_extraction_service import extract_invoice
from app.services.invoice_ocr_service import InvoiceOCRService
from app.services.invoice_preprocessing_service import preprocess_document
from app.services.invoice_reconciliation_service import reconcile_invoice
from app.services.invoice_transaction_service import invoice_to_transaction
from app.services.invoice_validation_service import validate_invoice
from app.services.secure_upload_service import validate_content_size, validate_filename
from app.dependencies import permissions
from app.dependencies.security import enforce_organization, get_current_user
from app.services.invoice_ocr_service import InvoiceOCRUnavailableError
from datetime import datetime, timezone
from typing import Any, Dict, List

router = APIRouter(prefix="/invoices", tags=["Invoices"])


class OCRUnavailableError(AppError):
    status_code = 503


def _record_or_404(invoice_id: str, settings: Settings, user, request=None):
    try:
        record = invoice_store.get(invoice_id, settings)
    except FileNotFoundError as exc: raise DocumentNotFoundError(f"Invoice '{invoice_id}' was not found", {"invoice_id": invoice_id}) from exc
    if not record.get("organization_id"):
        raise DocumentNotFoundError(f"Invoice '{invoice_id}' was not found", {"invoice_id": invoice_id})
    enforce_organization(record.get("organization_id"), user, request)
    return record


@router.get("", summary="Invoices uploaded by your organisation")
def list_invoices(user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> List[Dict[str, Any]]:
    items = []
    for record in invoice_store.list_all(settings):
        if record.get("organization_id") != user.get("organization_id"):
            continue
        extracted = record.get("extracted") or {}
        items.append({
            "invoice_id": record["invoice_id"], "filename": record["filename"], "uploaded_at": record.get("uploaded_at"),
            "vendor": extracted.get("vendor"), "invoice_number": extracted.get("invoice_number"),
            "invoice_date": extracted.get("invoice_date"), "total_amount": extracted.get("total_amount"),
            "currency": extracted.get("currency", "INR"), "validation_status": (record.get("validation") or {}).get("status"),
        })
    return sorted(items, key=lambda i: i.get("uploaded_at") or "", reverse=True)


@router.post("/upload", response_model=InvoiceUploadResponse, status_code=201)
async def upload_invoice(file: UploadFile = File(...), request: Request = None, user=Depends(get_current_user), settings: Settings = Depends(get_settings)):
    permissions.require(user, "data.import", "Your role cannot upload invoices.")
    filename = validate_filename(file.filename or "invoice", request=request, settings=settings)
    extension = Path(filename).suffix.lower()
    if extension not in {".jpg", ".jpeg", ".png", ".tiff", ".bmp", ".webp", ".pdf"}:
        raise UnsupportedFileTypeError("Unsupported file type. Upload the invoice as JPG, PNG, TIFF, BMP, WEBP or PDF.", {"filename": filename})
    content = await file.read()
    validate_content_size(content, settings, request=request)
    invoice_id = uuid4().hex
    pages = preprocess_document(content, extension)
    try:
        ocr_results = InvoiceOCRService().recognize_document(pages)
    except InvoiceOCRUnavailableError as exc:
        raise OCRUnavailableError("Invoice reading is unavailable on this server: the OCR engine (PaddleOCR) is not installed or failed to load.") from exc
    extracted = extract_invoice(ocr_results, invoice_id)
    validation = validate_invoice(extracted)
    record = {"invoice_id": invoice_id, "filename": filename, "organization_id": user.get("organization_id"), "uploaded_at": datetime.now(timezone.utc).isoformat(), "uploaded_by": user.get("email"), "status": InvoiceStatus.VALIDATED.value, "ocr": [item.model_dump() for item in ocr_results], "extracted": extracted.model_dump(), "validation": validation.model_dump()}
    invoice_store.save(record, settings)
    (settings.DATA_DIR / "invoices").mkdir(parents=True, exist_ok=True)
    (settings.DATA_DIR / "invoices" / f"{invoice_id}{extension}").write_bytes(content)
    return InvoiceUploadResponse(invoice_id=invoice_id, filename=filename, status=InvoiceStatus.VALIDATED, message="Invoice processed, extracted, and validated")


@router.get("/{invoice_id}", response_model=InvoiceDetailResponse)
def get_invoice(invoice_id: str, settings: Settings = Depends(get_settings), user=Depends(get_current_user), request: Request = None):
    record = _record_or_404(invoice_id, settings, user, request)
    ocr = record.get("ocr", [])
    combined_ocr = OCRResult(text="\n".join(item.get("text", "") for item in ocr), tokens=[token for item in ocr for token in item.get("tokens", [])]) if ocr else None
    return InvoiceDetailResponse(invoice_id=invoice_id, filename=record["filename"], status=record["status"], ocr=combined_ocr, extracted=record.get("extracted"), validation=record.get("validation"))


@router.post("/{invoice_id}/validate", response_model=InvoiceValidationResult)
def validate_endpoint(invoice_id: str, settings: Settings = Depends(get_settings), user=Depends(get_current_user), request: Request = None):
    permissions.require(user, "data.import", "Your role cannot re-validate invoices.")
    record = _record_or_404(invoice_id, settings, user, request)
    result = validate_invoice(InvoiceData(**record["extracted"]))
    record["validation"] = result.model_dump(); invoice_store.save(record, settings)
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
    record = _record_or_404(invoice_id, settings, user, http_request)
    return detect_duplicate(InvoiceData(**record["extracted"]), request.candidates)
