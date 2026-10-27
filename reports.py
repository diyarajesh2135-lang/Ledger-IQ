"""Reporting API for JSON and downloadable PDF exports."""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse

from app.config import Settings, get_settings
from app.models.report_schemas import AuditReport, FinancialReport
from app.services import dataset_store, report_service
from app.dependencies.security import enforce_organization, get_optional_user

router = APIRouter(prefix="/reports", tags=["Reports"])


def _validate_dataset(dataset_id: str, settings: Settings, user=None, request=None) -> None:
    meta = dataset_store.load_dataset_meta(dataset_id, settings)
    if user:
        enforce_organization(meta.get("organization_id"), user, request)


@router.get("/{dataset_id}/financial", response_model=FinancialReport)
def financial_report(dataset_id: str, settings: Settings = Depends(get_settings), user=Depends(get_optional_user), request: Request = None) -> FinancialReport:
    _validate_dataset(dataset_id, settings, user, request)
    report, _ = report_service.save_report_json("financial", dataset_id, settings)
    return report


@router.get("/{dataset_id}/audit", response_model=AuditReport)
def audit_report(dataset_id: str, settings: Settings = Depends(get_settings), user=Depends(get_optional_user), request: Request = None) -> AuditReport:
    _validate_dataset(dataset_id, settings, user, request)
    report, _ = report_service.save_report_json("audit", dataset_id, settings)
    return report


@router.get("/{dataset_id}/financial/pdf", response_class=FileResponse)
def financial_report_pdf(dataset_id: str, settings: Settings = Depends(get_settings), user=Depends(get_optional_user), request: Request = None) -> FileResponse:
    _validate_dataset(dataset_id, settings, user, request)
    _, path = report_service.save_report_pdf("financial", dataset_id, settings)
    return FileResponse(path, media_type="application/pdf", filename=path.name)


@router.get("/{dataset_id}/audit/pdf", response_class=FileResponse)
def audit_report_pdf(dataset_id: str, settings: Settings = Depends(get_settings), user=Depends(get_optional_user), request: Request = None) -> FileResponse:
    _validate_dataset(dataset_id, settings, user, request)
    _, path = report_service.save_report_pdf("audit", dataset_id, settings)
    return FileResponse(path, media_type="application/pdf", filename=path.name)
