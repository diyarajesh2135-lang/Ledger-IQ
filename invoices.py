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
from app.services import invoice_store
from app.services.invoice_duplicate_service import detect_duplicate
from app.services.invoice_extraction_service import extract_invoice
from app.services.invoice_ocr_service import InvoiceOCRService
from app.services.invoice_preprocessing_service import preprocess_document
from app.services.invoice_reconciliation_service import reconcile_invoice
from app.services.invoice_transaction_service import invoice_to_transaction
from app.services.invoice_validation_service import validate_invoice
from app.services.secure_upload_service import validate_content_size, validate_filename
from app.dependencies.security import enforce_organization, get_optional_user

router = APIRouter(prefix="/invoices", tags=["Invoices"])


def _record_or_404(invoice_id: str, settings: Settings, user=None, request=None):
    try:
        record = invoice_store.get(invoice_id, settings)
    except FileNotFoundError as exc: raise DocumentNotFoundError(f"Invoice '{invoice_id}' was not found", {"invoice_id": invoice_id}) from exc
    if user:
        enforce_organization(record.get("organization_id"), user, request)
    return record


@router.post("/upload", response_model=InvoiceUploadResponse, status_code=201)
async def upload_invoice(file: UploadFile = File(...), request: Request = None, user=Depends(get_optional_user), settings: Settings = Depends(get_settings)):
    filename = validate_filename(file.filename or "invoice", request=request, settings=settings)
    extension = Path(filename).suffix.lower()
    if extension not in {".jpg", ".jpeg", ".png", ".tiff", ".bmp", ".webp", ".pdf"}:
        raise UnsupportedFileTypeError("Unsupported invoice type", {"filename": filename})
    content = await file.read()
    validate_content_size(content, settings, request=request)
    invoice_id = uuid4().hex
    pages = preprocess_document(content, extension)
    ocr_results = InvoiceOCRService().recognize_document(pages)
    extracted = extract_invoice(ocr_results, invoice_id)
    validation = validate_invoice(extracted)
    record = {"invoice_id": invoice_id, "filename": filename, "organization_id": getattr(getattr(request, "state", None), "user", {}).get("organization_id"), "status": InvoiceStatus.VALIDATED.value, "ocr": [item.model_dump() for item in ocr_results], "extracted": extracted.model_dump(), "validation": validation.model_dump()}
    invoice_store.save(record, settings)
    (settings.DATA_DIR / "invoices").mkdir(parents=True, exist_ok=True)
    (settings.DATA_DIR / "invoices" / f"{invoice_id}{extension}").write_bytes(content)
    return InvoiceUploadResponse(invoice_id=invoice_id, filename=filename, status=InvoiceStatus.VALIDATED, message="Invoice processed, extracted, and validated")


@router.get("/{invoice_id}", response_model=InvoiceDetailResponse)
def get_invoice(invoice_id: str, settings: Settings = Depends(get_settings), user=Depends(get_optional_user), request: Request = None):
    record = _record_or_404(invoice_id, settings, user, request)
    ocr = record.get("ocr", [])
    combined_ocr = OCRResult(text="\n".join(item.get("text", "") for item in ocr), tokens=[token for item in ocr for token in item.get("tokens", [])]) if ocr else None
    return InvoiceDetailResponse(invoice_id=invoice_id, filename=record["filename"], status=record["status"], ocr=combined_ocr, extracted=record.get("extracted"), validation=record.get("validation"))


@router.post("/{invoice_id}/validate", response_model=InvoiceValidationResult)
def validate_endpoint(invoice_id: str, settings: Settings = Depends(get_settings), user=Depends(get_optional_user), request: Request = None):
    record = _record_or_404(invoice_id, settings, user, request)
    result = validate_invoice(InvoiceData(**record["extracted"]))
    record["validation"] = result.model_dump(); invoice_store.save(record, settings)
    return result


@router.post("/{invoice_id}/transaction", response_model=InvoiceTransactionResponse)
def transaction_endpoint(invoice_id: str, settings: Settings = Depends(get_settings), user=Depends(get_optional_user), request: Request = None):
    record = _record_or_404(invoice_id, settings, user, request)
    transaction = invoice_to_transaction(InvoiceData(**record["extracted"]), row_id=0)
    return InvoiceTransactionResponse(invoice_id=invoice_id, transaction=transaction)


@router.post("/{invoice_id}/reconcile", response_model=ReconciliationResult)
def reconcile_endpoint(invoice_id: str, request: InvoiceReconciliationRequest, settings: Settings = Depends(get_settings), user=Depends(get_optional_user), http_request: Request = None):
    record = _record_or_404(invoice_id, settings, user, http_request)
    return reconcile_invoice(InvoiceData(**record["extracted"]), request.transactions)


@router.post("/{invoice_id}/duplicate-check", response_model=DuplicateDetectionResult)
def duplicate_endpoint(invoice_id: str, request: InvoiceDuplicateRequest, settings: Settings = Depends(get_settings), user=Depends(get_optional_user), http_request: Request = None):
    record = _record_or_404(invoice_id, settings, user, http_request)
    return detect_duplicate(InvoiceData(**record["extracted"]), request.candidates)
