"""Demo data: one click builds a labelled sample audit through the normal import, policy and run paths."""
from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException

from app.config import Settings, get_settings
from app.demo import seed as demo
from app.dependencies.security import get_current_user
from app.imports.service import ImportError_

router = APIRouter(prefix="/demo", tags=["Demo"])
WRITE_ROLES = ("ADMIN", "ACCOUNTANT", "CA_AUDITOR")


@router.post("/seed", summary="Create (or return) the sample audit 'Demo — Acme Traders, April 2025'")
def seed(user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> Dict[str, Any]:
    if user.get("role") not in WRITE_ROLES:
        raise HTTPException(status_code=403, detail="Your role cannot create audits.")
    try:
        return demo.seed(settings, organization_id=user["organization_id"], user_email=user.get("email"))
    except ImportError_ as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message) from exc
