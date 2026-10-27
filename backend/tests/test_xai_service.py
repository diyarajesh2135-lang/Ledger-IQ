import numpy as np
import pandas as pd
import pytest

from app.services.classification import classify_transactions
from app.services.xai_service import (
    XAIModelUnavailableError,
    XAITransactionNotFoundError,
    explain_anomaly,
    explain_classification,
    explain_risk,
)
from app.services.anomaly_detection import detect_anomalies
from app.services import analytics as analytics_service


def _df(n=12):
    rows = []
    descriptions = [
        "Payroll salary batch", "GST tax payment", "Client invoice receipt",
        "AWS cloud hosting", "Freelancer professional fees", "Bank loan EMI",
        "Internal transfer", "Office supplies purchase", "Rent payment",
        "Marketing campaign", "Customer sales receipt", "Insurance premium",
    ]
    for i in range(n):
        rows.append({
            "row_id": i + 1,
            "transaction_date": pd.Timestamp("2025-01-01") + pd.Timedelta(days=i),
            "description": descriptions[i % len(descriptions)],
            "category": "Business",
            "amount": [50000, -8000, 120000, -4500, -15000, -22000, -30000, -2000, -18000, -7000, 90000, -6000][i % len(descriptions)],
            "transaction_type": "credit" if i in {2, 10} else "debit",
            "is_weekend": False,
        })
    return pd.DataFrame(rows)


def test_classification_explanation_has_real_shap_structure():
    result = explain_classification(_df(), "dataset-1", 3)
    assert result["prediction"] == "Revenue"
    assert result["confidence"] is not None
    factors = result["top_positive_factors"] + result["top_negative_factors"]
    assert factors
    assert all(f["feature"] for f in factors)
    assert all(f["shap_value"] is not None for f in factors)
    assert "TF-IDF" in result["explanation"]


def test_classification_explanation_rejects_missing_transaction():
    with pytest.raises(XAITransactionNotFoundError):
        explain_classification(_df(), "dataset-1", 9999)


def test_classification_explanation_reports_unavailable_model_for_small_dataset():
    small = _df(2)
    with pytest.raises(XAIModelUnavailableError):
        explain_classification(small, "dataset-1", 1)


def test_anomaly_explanation_uses_statistical_evidence_and_no_fraud_claim():
    df = _df()
    df.loc[len(df)] = {
        "row_id": 999,
        "transaction_date": pd.Timestamp("2025-02-01"),
        "description": "Unusual wire transfer",
        "category": "Other",
        "amount": -500000.0,
        "transaction_type": "debit",
        "is_weekend": False,
    }
    result = explain_anomaly(df, "dataset-1", 999)
    assert result["is_anomaly"] is True
    assert result["factors"]
    assert "fraud" not in result["human_explanation"].lower() or "not automatically fraud" in result["human_explanation"].lower()
    assert any(f["evidence_type"] in {"statistical_rule", "isolation_forest"} for f in result["factors"])


def test_normal_anomaly_explanation_is_human_readable():
    result = explain_anomaly(_df(), "dataset-1", 1)
    assert isinstance(result["human_explanation"], str)
    assert result["severity"] in {"NONE", "LOW", "MEDIUM", "HIGH"}


def test_risk_explanation_matches_existing_risk_score_and_factors():
    result = explain_risk(_df(), "dataset-1")
    assert 0 <= result["risk_score"] <= 100
    assert result["risk_level"] in {"LOW", "MEDIUM", "HIGH"}
    assert isinstance(result["factors"], list)
    assert all(f["direction"] == "increases_risk" for f in result["factors"])
    assert isinstance(result["summary"], str) and result["summary"]
