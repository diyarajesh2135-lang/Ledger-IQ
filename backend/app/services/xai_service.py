"""Explainability layer for classification, anomaly detection, and risk.

This module does not change any existing analytical calculation. It reruns the
same public stages and exposes model evidence or explicit statistical/rule
evidence separately, with a human-readable summary for each response.
"""
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.naive_bayes import MultinomialNB

from app.core.exceptions import AppError
from app.services import analysis_pipeline, classification as classification_service


class XAITransactionNotFoundError(AppError):
    status_code = 404


class XAIModelUnavailableError(AppError):
    status_code = 422


def _find_row(df: pd.DataFrame, transaction_id: int) -> pd.Series:
    matches = df[df["row_id"].astype(int) == int(transaction_id)]
    if matches.empty:
        raise XAITransactionNotFoundError(
            f"No transaction found with row_id '{transaction_id}'.",
            {"transaction_id": transaction_id},
        )
    return matches.iloc[0]


def _combined_text(df: pd.DataFrame) -> pd.Series:
    return (
        df.get("description", pd.Series("", index=df.index)).fillna("").astype(str)
        + " "
        + df.get("category", pd.Series("", index=df.index)).fillna("").astype(str)
    ).str.strip()


def _fit_existing_nb(df: pd.DataFrame) -> Tuple[TfidfVectorizer, MultinomialNB, pd.Series]:
    texts = _combined_text(df)
    labels = [
        classification_service._classify_text(text, str(transaction_type))
        for text, transaction_type in zip(
            texts,
            df.get("transaction_type", pd.Series("unknown", index=df.index)).fillna("unknown").astype(str),
        )
    ]
    if len(set(labels)) < 2 or int((texts.str.len() > 0).sum()) < 5:
        raise XAIModelUnavailableError(
            "Detailed model-level explanation is unavailable for this dataset configuration; "
            "the existing classifier did not train its probability model.",
            {"reason": "fewer than two classes or fewer than five non-empty descriptions"},
        )
    vectorizer = TfidfVectorizer(min_df=1, ngram_range=(1, 2), stop_words="english")
    features = vectorizer.fit_transform(texts)
    model = MultinomialNB().fit(features, np.asarray(labels))
    return vectorizer, model, texts


def _shap_factors(
    df: pd.DataFrame, row_index: Any, predicted_category: str, top_n: int = 5
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    try:
        import shap
    except ImportError as exc:  # pragma: no cover - dependency is pinned
        raise XAIModelUnavailableError(
            "SHAP is not installed; detailed model-level explanation is unavailable.",
            {"reason": "missing shap dependency"},
        ) from exc

    vectorizer, model, texts = _fit_existing_nb(df)
    feature_names = vectorizer.get_feature_names_out().tolist()
    background = vectorizer.transform(texts).toarray()
    row_position = list(df.index).index(row_index)
    row_vector = background[row_position : row_position + 1]

    # Permutation SHAP works with MultinomialNB's predict_proba API and returns
    # actual model-attribution values for the fitted TF-IDF feature space.
    explainer = shap.Explainer(
        model.predict_proba,
        background,
        feature_names=feature_names,
        algorithm="permutation",
    )
    explanation = explainer(row_vector, max_evals=max(2 * len(feature_names) + 1, 20))
    class_index = list(model.classes_).index(predicted_category)
    values = np.asarray(explanation.values)
    if values.ndim == 3:
        values = values[0, :, class_index]
    elif values.ndim == 2:
        values = values[0]
    else:
        values = values.reshape(-1)
    feature_values = row_vector[0]

    factors = []
    for name, value, shap_value in zip(feature_names, feature_values, values):
        if float(value) == 0.0 and float(shap_value) == 0.0:
            continue
        direction = "positive" if float(shap_value) >= 0 else "negative"
        factors.append({
            "feature": name,
            "feature_value": round(float(value), 6),
            "shap_value": round(float(shap_value), 6),
            "contribution": round(abs(float(shap_value)), 6),
            "direction": direction,
            "evidence_type": "model",
        })
    positive = sorted(
        [factor for factor in factors if factor["direction"] == "positive"],
        key=lambda factor: factor["shap_value"], reverse=True,
    )[:top_n]
    negative = sorted(
        [factor for factor in factors if factor["direction"] == "negative"],
        key=lambda factor: abs(factor["shap_value"]), reverse=True,
    )[:top_n]
    return positive, negative


def explain_classification(df: pd.DataFrame, dataset_id: str, transaction_id: int) -> Dict[str, Any]:
    classified = classification_service.classify_transactions(df)
    row = _find_row(classified, transaction_id)
    predicted = str(row["predicted_category"])
    confidence = row.get("classification_confidence")
    positive, negative = _shap_factors(classified, row.name, predicted)

    if positive:
        lead = ", ".join(f["feature"] for f in positive[:3])
        human = f"The transaction was classified as {predicted} primarily because the TF-IDF features {lead} increased the model's probability for this category."
    else:
        human = f"The transaction was classified as {predicted}; no non-zero top TF-IDF attribution was returned for this row."
    return {
        "dataset_id": dataset_id,
        "transaction_id": int(transaction_id),
        "prediction": predicted,
        "confidence": float(confidence) if pd.notna(confidence) else None,
        "top_positive_factors": positive,
        "top_negative_factors": negative,
        "explanation": human,
        "limitation": "The final category is produced by the existing rule classifier; SHAP explains the separate self-trained Naive Bayes probability signal." if positive or negative else None,
    }


def explain_anomaly(df: pd.DataFrame, dataset_id: str, transaction_id: int) -> Dict[str, Any]:
    classified = classification_service.classify_transactions(df)
    scored = analysis_pipeline.run_anomaly_stage(classified, dataset_id)["_df"]
    row = _find_row(scored, transaction_id)
    factors: List[Dict[str, Any]] = []
    reasons = list(row.get("anomaly_reasons", [])) if isinstance(row.get("anomaly_reasons"), list) else []
    amount = float(abs(row.get("amount", 0.0)))
    median = float(scored["amount"].abs().median()) if not scored.empty else 0.0
    z = None
    if len(scored) > 1 and float(scored["amount"].abs().std()) > 0:
        z = (amount - float(scored["amount"].abs().mean())) / float(scored["amount"].abs().std())
    if any("median" in reason.lower() or "statistical outlier" in reason.lower() for reason in reasons):
        factors.append({
            "feature": "amount",
            "value": amount,
            "reason": "; ".join(reason for reason in reasons if "median" in reason.lower() or "statistical outlier" in reason.lower()),
            "contribution": None,
            "evidence_type": "statistical_rule",
        })
    if any("category" in reason.lower() for reason in reasons):
        factors.append({
            "feature": "category_zscore",
            "value": None,
            "reason": "; ".join(reason for reason in reasons if "category" in reason.lower()),
            "contribution": None,
            "evidence_type": "statistical_rule",
        })
    if bool(row["is_anomaly"]) and not factors:
        factors.append({
            "feature": "isolation_forest",
            "value": float(row["anomaly_score"]),
            "reason": "Isolation Forest flagged this transaction as a multivariate behavioral outlier.",
            "contribution": None,
            "evidence_type": "isolation_forest",
        })
    if not bool(row["is_anomaly"]):
        human = "This transaction was not flagged as anomalous by the existing Isolation Forest/statistical-rule detector."
        severity = "NONE"
    else:
        severity = "HIGH" if float(row["anomaly_score"]) >= 0.75 else "MEDIUM" if float(row["anomaly_score"]) >= 0.45 else "LOW"
        reason_text = "; ".join(reasons) if reasons else "it was isolated as a multivariate behavioral outlier"
        human = "This transaction was flagged as anomalous or unusual by the existing detector because " + reason_text.rstrip(".") + ". It requires human review and is not automatically fraud."
    return {
        "dataset_id": dataset_id,
        "transaction_id": int(transaction_id),
        "is_anomaly": bool(row["is_anomaly"]),
        "severity": severity,
        "anomaly_score": float(row["anomaly_score"]),
        "factors": factors,
        "human_explanation": human,
        "limitation": "Isolation Forest contribution values are not exposed because an exact per-feature contribution is not available from this model API." if bool(row["is_anomaly"]) else None,
    }


def _risk_factor_value(factor: Dict[str, Any], df: pd.DataFrame, analytics: Dict[str, Any]) -> Any:
    name = factor["factor"]
    if name == "Negative net cash flow" or name == "Thin cash flow margin":
        return analytics.get("net_cash_flow")
    if name == "High operating expense ratio":
        inflow = float(analytics.get("total_inflow", 0.0))
        return round(float(analytics.get("operating_expense_total", 0.0)) / inflow, 4) if inflow else None
    if name == "Anomalous transactions detected":
        total = int(analytics.get("total_transactions", len(df)))
        return round(int(df["is_anomaly"].sum()) / total, 4) if total else 0.0
    if name == "Unusually large transactions present":
        median = float(df["amount"].abs().median()) if not df.empty else 0.0
        return int((df["amount"].abs() >= 10 * median).sum()) if median else 0
    if name == "Category concentration risk":
        return analytics.get("income_expense_breakdown", {})
    return None


def explain_risk(df: pd.DataFrame, dataset_id: str) -> Dict[str, Any]:
    classified = classification_service.classify_transactions(df)
    scored = analysis_pipeline.run_anomaly_stage(classified, dataset_id)["_df"]
    analytics = analysis_pipeline.run_analytics_stage(scored, dataset_id)
    risk = analysis_pipeline.run_risk_stage(scored, analytics, dataset_id)
    factors = [
        {
            "factor": item["factor"],
            "value": _risk_factor_value(item, scored, analytics),
            "points": float(item["points"]),
            "direction": "increases_risk",
            "explanation": item["detail"],
            "evidence_type": "rule_based",
        }
        for item in risk.get("contributing_factors", [])
    ]
    return {
        "dataset_id": dataset_id,
        "risk_score": float(risk["risk_score"]),
        "risk_level": risk["risk_level"],
        "factors": factors,
        "summary": risk["explanation"],
        "limitation": "Risk factors are transparent rule-based contributions from the existing risk calculation; they are not causal claims.",
    }
