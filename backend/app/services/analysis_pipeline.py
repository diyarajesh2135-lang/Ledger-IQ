"""
End-to-end financial intelligence pipeline orchestrator.

Given a preprocessed transaction DataFrame (as produced by
`services.preprocessing` and persisted via `services.dataset_store`), runs:

    classification -> anomaly detection -> analytics -> risk -> recommendations

and returns a single dict matching `FullAnalysisResponse`, or individual
stage results for the narrower per-stage endpoints.
"""
from typing import Any, Dict

import pandas as pd

from app.core.exceptions import AppError
from app.services import (
    analytics as analytics_service,
    classification as classification_service,
    anomaly_detection as anomaly_service,
    recommendations as recommendations_service,
    risk_assessment as risk_service,
)
from app.logging_config import get_logger

logger = get_logger(__name__)


class EmptyDatasetError(AppError):
    """Raised when an analysis stage is run against a dataset with zero rows."""

    status_code = 422


def _row_to_dict(row: pd.Series) -> Dict[str, Any]:
    date_val = row.get("transaction_date")
    date_str = None
    if pd.notna(date_val):
        date_str = pd.Timestamp(date_val).strftime("%Y-%m-%d")
    return {**row.to_dict(), "transaction_date": date_str}


def run_classification_stage(df: pd.DataFrame, dataset_id: str) -> Dict[str, Any]:
    if df.empty:
        raise EmptyDatasetError("Cannot classify an empty dataset.")
    classified = classification_service.classify_transactions(df)
    breakdown = classification_service.category_breakdown(classified)
    transactions = [
        {
            "row_id": int(r["row_id"]),
            "transaction_date": (
                pd.Timestamp(r["transaction_date"]).strftime("%Y-%m-%d")
                if pd.notna(r.get("transaction_date")) else None
            ),
            "description": str(r.get("description", "")),
            "amount": float(r["amount"]),
            "transaction_type": str(r.get("transaction_type", "unknown")),
            "predicted_category": str(r["predicted_category"]),
            "classification_confidence": (
                float(r["classification_confidence"])
                if pd.notna(r.get("classification_confidence")) else None
            ),
        }
        for _, r in classified.iterrows()
    ]
    return {
        "dataset_id": dataset_id,
        "total_transactions": len(classified),
        "category_breakdown": breakdown,
        "transactions": transactions,
        "_df": classified,  # internal, stripped before serialization by caller if unused
    }


def run_anomaly_stage(classified_df: pd.DataFrame, dataset_id: str) -> Dict[str, Any]:
    if classified_df.empty:
        raise EmptyDatasetError("Cannot run anomaly detection on an empty dataset.")
    scored = anomaly_service.detect_anomalies(classified_df)
    total = len(scored)
    total_anomalies = int(scored["is_anomaly"].sum())
    transactions = [
        {
            "row_id": int(r["row_id"]),
            "transaction_date": (
                pd.Timestamp(r["transaction_date"]).strftime("%Y-%m-%d")
                if pd.notna(r.get("transaction_date")) else None
            ),
            "description": str(r.get("description", "")),
            "amount": float(r["amount"]),
            "predicted_category": r.get("predicted_category"),
            "is_anomaly": bool(r["is_anomaly"]),
            "anomaly_score": float(r["anomaly_score"]),
            "anomaly_reasons": list(r["anomaly_reasons"]) if isinstance(r["anomaly_reasons"], list) else [],
        }
        for _, r in scored.iterrows()
    ]
    method = (
        "IsolationForest + statistical rules"
        if total >= anomaly_service.MIN_ROWS_FOR_ISOLATION_FOREST
        else "statistical rules only (dataset too small for IsolationForest)"
    )
    return {
        "dataset_id": dataset_id,
        "total_transactions": total,
        "total_anomalies": total_anomalies,
        "anomaly_rate": round(total_anomalies / total, 4) if total else 0.0,
        "method": method,
        "transactions": transactions,
        "_df": scored,
    }


def run_analytics_stage(scored_df: pd.DataFrame, dataset_id: str) -> Dict[str, Any]:
    if scored_df.empty:
        raise EmptyDatasetError("Cannot compute analytics on an empty dataset.")
    result = analytics_service.compute_analytics(scored_df)
    return {"dataset_id": dataset_id, **result}


def run_risk_stage(scored_df: pd.DataFrame, analytics: Dict[str, Any], dataset_id: str) -> Dict[str, Any]:
    if scored_df.empty:
        raise EmptyDatasetError("Cannot assess risk on an empty dataset.")
    result = risk_service.assess_risk(scored_df, analytics)
    return {"dataset_id": dataset_id, **result}


def run_recommendations_stage(
    scored_df: pd.DataFrame, analytics: Dict[str, Any], risk: Dict[str, Any], dataset_id: str
) -> Dict[str, Any]:
    if scored_df.empty:
        raise EmptyDatasetError("Cannot generate recommendations for an empty dataset.")
    recs = recommendations_service.generate_recommendations(scored_df, analytics, risk)
    return {"dataset_id": dataset_id, "total_recommendations": len(recs), "recommendations": recs}


def run_full_pipeline(df: pd.DataFrame, dataset_id: str, original_filename: str) -> Dict[str, Any]:
    if df.empty:
        raise EmptyDatasetError(
            "Cannot run the analysis pipeline on an empty dataset "
            "(the uploaded file had no usable rows after preprocessing)."
        )

    classification_result = run_classification_stage(df, dataset_id)
    classified_df = classification_result.pop("_df")

    anomaly_result = run_anomaly_stage(classified_df, dataset_id)
    scored_df = anomaly_result.pop("_df")

    analytics_result = run_analytics_stage(scored_df, dataset_id)
    risk_result = run_risk_stage(scored_df, analytics_result, dataset_id)
    recommendations_result = run_recommendations_stage(
        scored_df, analytics_result, risk_result, dataset_id
    )

    logger.info(
        "Full pipeline complete for dataset %s: %d txns, %d anomalies, risk=%s (%.1f)",
        dataset_id, len(scored_df), anomaly_result["total_anomalies"],
        risk_result["risk_level"], risk_result["risk_score"],
    )

    return {
        "dataset_id": dataset_id,
        "original_filename": original_filename,
        "total_transactions": len(scored_df),
        "classification": classification_result,
        "anomaly_detection": anomaly_result,
        "analytics": analytics_result,
        "risk_assessment": risk_result,
        "recommendations": recommendations_result,
    }
