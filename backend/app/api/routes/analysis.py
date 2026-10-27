"""
Financial intelligence pipeline endpoints.

Operates on an already-uploaded dataset (see `upload.py` for ingestion):

    classify        -> POST /api/v1/analysis/{dataset_id}/classify
    anomalies       -> POST /api/v1/analysis/{dataset_id}/anomalies
    analytics       -> GET  /api/v1/analysis/{dataset_id}/analytics
    risk             -> GET  /api/v1/analysis/{dataset_id}/risk
    recommendations -> GET  /api/v1/analysis/{dataset_id}/recommendations
    full pipeline    -> POST /api/v1/analysis/{dataset_id}/full
"""
from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.config import Settings, get_settings
from app.models.schemas import (
    AnalyticsResponse,
    AnomalyDetectionResponse,
    ClassificationResponse,
    FullAnalysisResponse,
    RecommendationsResponse,
    RiskAssessmentResponse,
)
from app.models.xai_schemas import (
    AnomalyExplainRequest,
    AnomalyExplanation,
    ClassificationExplainRequest,
    ClassificationExplanation,
    RiskExplanation,
)
from app.dependencies.security import enforce_organization, get_current_user
from app.services import analysis_pipeline, dataset_store
from app.services import xai_service
from app.logging_config import get_logger

logger = get_logger(__name__)


def require_dataset_access(dataset_id: str, request: Request, settings: Settings = Depends(get_settings),
                           user=Depends(get_current_user)) -> None:
    """Every analysis endpoint operates only on the caller's own datasets."""
    meta = dataset_store.load_dataset_meta(dataset_id, settings)
    if not meta.get("organization_id"):
        raise HTTPException(status_code=404, detail="Resource not found.")
    enforce_organization(meta.get("organization_id"), user, request)


router = APIRouter(prefix="/analysis", tags=["Financial Intelligence Pipeline"],
                   dependencies=[Depends(require_dataset_access)])


@router.post(
    "/{dataset_id}/classify",
    response_model=ClassificationResponse,
    summary="Classify transactions into CA-relevant categories",
)
def classify(dataset_id: str, settings: Settings = Depends(get_settings)) -> ClassificationResponse:
    df = dataset_store.load_dataset_df(dataset_id, settings)
    result = analysis_pipeline.run_classification_stage(df, dataset_id)
    result.pop("_df", None)
    return ClassificationResponse(**result)


@router.post(
    "/{dataset_id}/anomalies",
    response_model=AnomalyDetectionResponse,
    summary="Detect anomalous transactions (Isolation Forest + statistical rules)",
)
def detect_anomalies(dataset_id: str, settings: Settings = Depends(get_settings)) -> AnomalyDetectionResponse:
    df = dataset_store.load_dataset_df(dataset_id, settings)
    classification_result = analysis_pipeline.run_classification_stage(df, dataset_id)
    classified_df = classification_result.pop("_df")
    result = analysis_pipeline.run_anomaly_stage(classified_df, dataset_id)
    result.pop("_df", None)
    return AnomalyDetectionResponse(**result)


@router.get(
    "/{dataset_id}/analytics",
    response_model=AnalyticsResponse,
    summary="Compute real financial analytics for the dataset",
)
def get_analytics(dataset_id: str, settings: Settings = Depends(get_settings)) -> AnalyticsResponse:
    df = dataset_store.load_dataset_df(dataset_id, settings)
    classification_result = analysis_pipeline.run_classification_stage(df, dataset_id)
    classified_df = classification_result.pop("_df")
    anomaly_result = analysis_pipeline.run_anomaly_stage(classified_df, dataset_id)
    scored_df = anomaly_result.pop("_df")
    result = analysis_pipeline.run_analytics_stage(scored_df, dataset_id)
    return AnalyticsResponse(**result)


@router.get(
    "/{dataset_id}/risk",
    response_model=RiskAssessmentResponse,
    summary="Compute a transparent financial risk score",
)
def get_risk(dataset_id: str, settings: Settings = Depends(get_settings)) -> RiskAssessmentResponse:
    df = dataset_store.load_dataset_df(dataset_id, settings)
    classification_result = analysis_pipeline.run_classification_stage(df, dataset_id)
    classified_df = classification_result.pop("_df")
    anomaly_result = analysis_pipeline.run_anomaly_stage(classified_df, dataset_id)
    scored_df = anomaly_result.pop("_df")
    analytics_result = analysis_pipeline.run_analytics_stage(scored_df, dataset_id)
    result = analysis_pipeline.run_risk_stage(scored_df, analytics_result, dataset_id)
    return RiskAssessmentResponse(**result)


@router.get(
    "/{dataset_id}/recommendations",
    response_model=RecommendationsResponse,
    summary="Generate CA recommendations from actual findings",
)
def get_recommendations(dataset_id: str, settings: Settings = Depends(get_settings)) -> RecommendationsResponse:
    df = dataset_store.load_dataset_df(dataset_id, settings)
    classification_result = analysis_pipeline.run_classification_stage(df, dataset_id)
    classified_df = classification_result.pop("_df")
    anomaly_result = analysis_pipeline.run_anomaly_stage(classified_df, dataset_id)
    scored_df = anomaly_result.pop("_df")
    analytics_result = analysis_pipeline.run_analytics_stage(scored_df, dataset_id)
    risk_result = analysis_pipeline.run_risk_stage(scored_df, analytics_result, dataset_id)
    result = analysis_pipeline.run_recommendations_stage(scored_df, analytics_result, risk_result, dataset_id)
    return RecommendationsResponse(**result)


@router.post(
    "/{dataset_id}/full",
    response_model=FullAnalysisResponse,
    status_code=status.HTTP_200_OK,
    summary="Run the complete end-to-end pipeline: classify -> anomalies -> analytics -> risk -> recommendations",
)
def run_full_pipeline(dataset_id: str, settings: Settings = Depends(get_settings)) -> FullAnalysisResponse:
    df = dataset_store.load_dataset_df(dataset_id, settings)
    meta = dataset_store.load_dataset_meta(dataset_id, settings)
    result = analysis_pipeline.run_full_pipeline(df, dataset_id, meta.get("original_filename", ""))
    return FullAnalysisResponse(**result)


@router.post(
    "/{dataset_id}/classification/explain",
    response_model=ClassificationExplanation,
    summary="Explain an individual transaction classification",
)
def explain_classification(
    dataset_id: str,
    request: ClassificationExplainRequest,
    settings: Settings = Depends(get_settings),
) -> ClassificationExplanation:
    df = dataset_store.load_dataset_df(dataset_id, settings)
    return ClassificationExplanation(**xai_service.explain_classification(df, dataset_id, request.transaction_id))


@router.post(
    "/{dataset_id}/anomalies/explain",
    response_model=AnomalyExplanation,
    summary="Explain why an individual transaction was or was not flagged",
)
def explain_anomaly(
    dataset_id: str,
    request: AnomalyExplainRequest,
    settings: Settings = Depends(get_settings),
) -> AnomalyExplanation:
    df = dataset_store.load_dataset_df(dataset_id, settings)
    return AnomalyExplanation(**xai_service.explain_anomaly(df, dataset_id, request.transaction_id))


@router.get(
    "/{dataset_id}/risk/explain",
    response_model=RiskExplanation,
    summary="Explain the existing financial risk score",
)
def explain_risk(dataset_id: str, settings: Settings = Depends(get_settings)) -> RiskExplanation:
    df = dataset_store.load_dataset_df(dataset_id, settings)
    return RiskExplanation(**xai_service.explain_risk(df, dataset_id))
