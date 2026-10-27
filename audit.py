"""Audit-assistance API and human-review workflow endpoints."""
from typing import List

from fastapi import APIRouter, Depends

from app.config import Settings, get_settings
from app.models.audit_schemas import (
    AuditFinding,
    AuditRunRequest,
    AuditRunResponse,
    AuditReviewUpdate,
    AuditSummary,
)
from app.services import audit_service, dataset_store

router = APIRouter(prefix="/audit", tags=["Audit Assistance"])


@router.post("/{dataset_id}/run", response_model=AuditRunResponse)
def run_audit(dataset_id: str, request: AuditRunRequest = AuditRunRequest(), settings: Settings = Depends(get_settings)) -> AuditRunResponse:
    dataset_store.load_dataset_meta(dataset_id, settings)
    result = audit_service.run_audit(
        dataset_id=dataset_id,
        settings=settings,
        expect_supporting_documents=request.expect_supporting_documents,
        run_policy_review=request.run_policy_review,
    )
    return AuditRunResponse(**result)


@router.get("/{dataset_id}/summary", response_model=AuditSummary)
def get_summary(dataset_id: str, settings: Settings = Depends(get_settings)) -> AuditSummary:
    dataset_store.load_dataset_meta(dataset_id, settings)
    return AuditSummary(**audit_service.get_summary(dataset_id, settings))


@router.get("/{dataset_id}/findings", response_model=List[AuditFinding])
def get_findings(dataset_id: str, settings: Settings = Depends(get_settings)) -> List[AuditFinding]:
    dataset_store.load_dataset_meta(dataset_id, settings)
    return [AuditFinding(**finding) for finding in audit_service.get_findings(dataset_id, settings)]


@router.get("/{dataset_id}/findings/{finding_id}", response_model=AuditFinding)
def get_finding(dataset_id: str, finding_id: str, settings: Settings = Depends(get_settings)) -> AuditFinding:
    dataset_store.load_dataset_meta(dataset_id, settings)
    return AuditFinding(**audit_service.get_finding(dataset_id, finding_id, settings))


@router.patch("/{dataset_id}/findings/{finding_id}/review", response_model=AuditFinding)
def update_review(
    dataset_id: str,
    finding_id: str,
    request: AuditReviewUpdate,
    settings: Settings = Depends(get_settings),
) -> AuditFinding:
    dataset_store.load_dataset_meta(dataset_id, settings)
    result = audit_service.update_review(dataset_id, finding_id, request.model_dump(exclude_none=True), settings)
    return AuditFinding(**result)
