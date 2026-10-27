"""Staged CSV/XLSX import: upload → preview & mapping → validation → commit."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status

from app.audit import workspace
from app.audit.models import ImportCommitRequest, ImportValidateRequest
from app.config import Settings, get_settings
from app.dependencies.security import get_current_user
from app.imports import fields as F
from app.imports import service
from app.services.secure_upload_service import validate_filename

router = APIRouter(prefix="/imports", tags=["Imports"])
WRITE_ROLES = ("ADMIN", "ACCOUNTANT", "CA_AUDITOR")


def _guard(user: dict) -> None:
    if user.get("role") not in WRITE_ROLES:
        raise HTTPException(status_code=403, detail="Your role cannot import data.")


def _err(exc: service.ImportError_) -> HTTPException:
    return HTTPException(status_code=exc.status, detail={"message": exc.message, **exc.details} if exc.details else exc.message)


def _record(user: dict, import_id: str, settings: Settings) -> Dict[str, Any]:
    try:
        return service.get_import(settings, import_id, user["organization_id"])
    except service.ImportError_ as exc:
        raise _err(exc) from exc


def _catalogue() -> Dict[str, Any]:
    return {"fields": F.FIELDS, "date_formats": [{"value": "auto", "label": "Detect automatically"}] + [{"value": f, "label": label} for f, label in F.DATE_FORMATS]}


def _public(record: Dict[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in record.items() if k not in ("source_path",)}


@router.get("/fields", summary="Mappable fields and supported date formats")
def fields(user=Depends(get_current_user)) -> Dict[str, Any]:
    return _catalogue()


@router.get("", summary="Imports in your organisation")
def list_imports(user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> List[Dict[str, Any]]:
    return service.list_imports(settings, user["organization_id"])


@router.post("", status_code=status.HTTP_201_CREATED, summary="Upload a transactions file (CSV, TSV or XLSX) for mapping")
async def upload(file: UploadFile = File(...), audit_id: Optional[str] = Form(default=None), request: Request = None,
                 user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> Dict[str, Any]:
    _guard(user)
    filename = validate_filename(file.filename or "transactions.csv", request=request, settings=settings)
    if audit_id:
        try:
            workspace.get_audit(settings, audit_id, user["organization_id"])
        except workspace.WorkspaceError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.message) from exc
    content = await file.read()
    try:
        record = service.create_import(settings, organization_id=user["organization_id"], user_email=user.get("email"), filename=filename,
                                       content=content, audit_id=audit_id)
    except service.ImportError_ as exc:
        raise _err(exc) from exc
    return {**_public(record), "preview": service.preview(settings, record), **_catalogue()}


@router.get("/{import_id}", summary="Import record, file preview and current mapping")
def get_import(import_id: str, user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> Dict[str, Any]:
    record = _record(user, import_id, settings)
    try:
        preview = service.preview(settings, record)
    except Exception:  # noqa: BLE001 - source missing: still show the stored record
        preview = None
    return {**_public(record), "preview": preview, **_catalogue()}


@router.post("/{import_id}/validate", summary="Validate the file with a mapping and options (does not import)")
def validate(import_id: str, body: ImportValidateRequest, user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> Dict[str, Any]:
    _guard(user)
    record = _record(user, import_id, settings)
    try:
        return service.validate(settings, record, body.mapping, body.options)
    except service.ImportError_ as exc:
        raise _err(exc) from exc


@router.post("/{import_id}/commit", summary="Import the validated rows")
def commit(import_id: str, body: ImportCommitRequest, user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> Dict[str, Any]:
    _guard(user)
    record = _record(user, import_id, settings)
    try:
        result = service.commit(settings, record, user_email=user.get("email"), acknowledge_rejections=body.acknowledge_rejections)
    except service.ImportError_ as exc:
        raise _err(exc) from exc
    if not result["already_committed"]:
        s = result["summary"]
        workspace.log_activity(settings, user["organization_id"], user.get("email"), "import",
                               f"Imported {s['accepted_rows']} transactions from {record['filename']}" + (f" ({s['rejected_rows']} rejected)" if s["rejected_rows"] else ""),
                               "dataset", result["dataset_id"], record.get("audit_id"))
    return {**result, "audit_id": record.get("audit_id")}


@router.delete("/{import_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None, summary="Discard an import that was not committed")
def discard(import_id: str, user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> None:
    _guard(user)
    record = _record(user, import_id, settings)
    try:
        service.discard(settings, record)
    except service.ImportError_ as exc:
        raise _err(exc) from exc
