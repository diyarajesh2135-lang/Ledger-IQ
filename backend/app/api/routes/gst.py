"""GST input tax credit reconciliation: purchase register vs GSTR-2B."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from fastapi.responses import Response

from app.audit import workspace
from app.config import Settings, get_settings
from app.dependencies.security import get_current_user
from app.gst import recon as engine
from app.gst import store
from app.services.secure_upload_service import validate_content_size, validate_filename

router = APIRouter(prefix="/gst", tags=["GST reconciliation"])
WRITE_ROLES = ("ADMIN", "ACCOUNTANT", "CA_AUDITOR")
DEMO = Path(__file__).resolve().parents[2] / "demo"
ALLOWED = {".csv", ".tsv", ".txt", ".xlsx", ".json"}


def _guard(user: dict) -> None:
    if user.get("role") not in WRITE_ROLES:
        raise HTTPException(status_code=403, detail="Your role cannot run GST reconciliations.")


def _err(exc: engine.GSTError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=exc.message)


def _create(settings: Settings, user: dict, name: str, period: Optional[str], books: bytes, books_name: str, b2b: bytes, b2b_name: str,
            tolerance: float) -> Dict[str, Any]:
    try:
        result = engine.run(books, books_name, b2b, b2b_name, tolerance)
    except engine.GSTError as exc:
        raise _err(exc) from exc
    recon = store.save(settings, organization_id=user["organization_id"], name=name, period=period, books_filename=books_name,
                       gstr2b_filename=b2b_name, result=result, created_by=user.get("email"))
    c = recon["summary"]["counts"]
    workspace.log_activity(settings, user["organization_id"], user.get("email"), "gst_recon",
                           f"GST reconciliation “{name}”: {c['matched']} matched, {c['mismatch']} mismatched, {c['books_only']} missing in GSTR-2B",
                           "gst_recon", recon["recon_id"])
    return recon


@router.get("/reconciliations", summary="Saved GST reconciliations")
def list_recons(user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> List[Dict[str, Any]]:
    return store.list_all(settings, user["organization_id"])


@router.post("/reconciliations", status_code=status.HTTP_201_CREATED, summary="Reconcile a purchase register with GSTR-2B")
async def create(request: Request, books: UploadFile = File(...), gstr2b: UploadFile = File(...), name: str = Form(default="GST reconciliation"),
                 period: Optional[str] = Form(default=None), tolerance: float = Form(default=1.0),
                 user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> Dict[str, Any]:
    _guard(user)
    files = []
    for f in (books, gstr2b):
        fname = validate_filename(f.filename or "file.csv", request=request, settings=settings)
        if Path(fname).suffix.lower() not in ALLOWED:
            raise HTTPException(status_code=415, detail=f"{fname}: use CSV, XLSX or the GSTR-2B JSON from the GST portal.")
        content = await f.read()
        validate_content_size(content, settings, request=request)
        files.append((content, fname))
    if not 0 <= tolerance <= 100:
        raise HTTPException(status_code=422, detail="Tolerance must be between ₹0 and ₹100.")
    return _create(settings, user, name.strip()[:120] or "GST reconciliation", period, files[0][0], files[0][1], files[1][0], files[1][1], tolerance)


@router.post("/reconciliations/sample", status_code=status.HTTP_201_CREATED, summary="Run the reconciliation on the bundled sample files")
def sample(user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> Dict[str, Any]:
    _guard(user)
    books, b2b = DEMO / "purchase_register_apr2025.csv", DEMO / "gstr2b_apr2025.json"
    return _create(settings, user, "Demo — Acme Traders, April 2025", "2025-04", books.read_bytes(), books.name, b2b.read_bytes(), b2b.name, 1.0)


@router.get("/reconciliations/{recon_id}", summary="One reconciliation with every invoice row")
def get_recon(recon_id: str, user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> Dict[str, Any]:
    try:
        return store.get(settings, user["organization_id"], recon_id)
    except engine.GSTError as exc:
        raise _err(exc) from exc


@router.delete("/reconciliations/{recon_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None, summary="Delete a reconciliation")
def delete_recon(recon_id: str, user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> None:
    _guard(user)
    try:
        store.delete(settings, user["organization_id"], recon_id)
    except engine.GSTError as exc:
        raise _err(exc) from exc


@router.get("/reconciliations/{recon_id}/export", summary="Download rows (kind=rows) or the supplier follow-up list (kind=followups) as CSV")
def export(recon_id: str, kind: str = "rows", user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> Response:
    try:
        recon = store.get(settings, user["organization_id"], recon_id)
    except engine.GSTError as exc:
        raise _err(exc) from exc
    body = store.followups_csv(recon) if kind == "followups" else store.rows_csv(recon)
    name = f"gst-{'supplier-followups' if kind == 'followups' else 'reconciliation'}-{recon_id}.csv"
    return Response("﻿" + body, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{name}"'})
