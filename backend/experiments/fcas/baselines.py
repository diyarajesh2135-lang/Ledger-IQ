"""Leakage-controlled experimental baselines over production-shaped features.

These wrappers deliberately do not change the production detector. All learned
feature statistics and the Isolation Forest are fitted on the designated
training period, then applied to the chronological evaluation period.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest


FEATURE_NAMES = (
    "amount",
    "abs_amount",
    "category_zscore",
    "is_weekend",
    "day_of_month",
    "is_credit",
)


def production_frame(canonical: pd.DataFrame) -> pd.DataFrame:
    """Map canonical rows to the fields consumed by production-style features."""
    out = canonical.copy()
    if "source_row_id" in out:
        out["row_id"] = out["source_row_id"].astype(str)
    else:
        out["row_id"] = out.index.astype(str)
    out["amount"] = pd.to_numeric(out["transaction_amount"], errors="coerce").astype(float)
    out["description"] = out.get("description", pd.Series("", index=out.index)).fillna("").astype(str)
    out["category"] = out.get("product_id", pd.Series("Other", index=out.index)).fillna("Other").astype(str)
    # Match the Phase 9B wrapper's explicit, fixed category convention.
    out["predicted_category"] = "Retail transaction"
    out["transaction_type"] = np.where(out["amount"] >= 0, "credit", "debit")
    dates = pd.to_datetime(out["transaction_date"], errors="coerce")
    out["is_weekend"] = dates.dt.dayofweek.isin([5, 6])
    return out


def _fit_feature_statistics(train_frame: pd.DataFrame) -> dict:
    amount = train_frame["amount"].astype(float)
    absolute = amount.abs()
    category = train_frame["predicted_category"].fillna("Other").astype(str)
    global_std = float(absolute.std()) if len(absolute) > 1 else 0.0
    global_std = global_std if np.isfinite(global_std) and global_std > 0 else 1.0
    means = absolute.groupby(category, sort=True).mean().to_dict()
    stds = absolute.groupby(category, sort=True).std().to_dict()
    safe_stds = {
        key: float(value) if pd.notna(value) and float(value) > 0 else global_std
        for key, value in stds.items()
    }
    return {
        "category_means": {key: float(value) for key, value in means.items()},
        "category_stds": safe_stds,
        "global_std": global_std,
        "abs_median": float(absolute.median()) if len(absolute) else 0.0,
        "abs_mean": float(absolute.mean()) if len(absolute) else 0.0,
        "abs_std": float(absolute.std()) if len(absolute) > 1 and pd.notna(absolute.std()) else 0.0,
    }


def _transform_features(frame: pd.DataFrame, stats: dict) -> pd.DataFrame:
    """Transform with training-only category/global statistics."""
    dates = pd.to_datetime(frame["transaction_date"], errors="coerce")
    absolute = frame["amount"].astype(float).abs()
    categories = frame["predicted_category"].fillna("Other").astype(str)
    means = categories.map(stats["category_means"]).fillna(stats["abs_mean"])
    stds = categories.map(stats["category_stds"]).fillna(stats["global_std"])
    return pd.DataFrame({
        "amount": frame["amount"].astype(float),
        "abs_amount": absolute,
        "category_zscore": (absolute - means) / stds,
        "is_weekend": frame["is_weekend"].fillna(False).astype(int),
        "day_of_month": dates.dt.day.fillna(15),
        "is_credit": (frame["transaction_type"] == "credit").astype(int),
    }, index=frame.index)[list(FEATURE_NAMES)].replace([np.inf, -np.inf], np.nan).fillna(0.0)


def _prepared(train: pd.DataFrame, evaluation: pd.DataFrame):
    train_frame, eval_frame = production_frame(train), production_frame(evaluation)
    stats = _fit_feature_statistics(train_frame)
    train_features = _transform_features(train_frame, stats)
    eval_features = _transform_features(eval_frame, stats)
    return train_frame, eval_frame, stats, train_features, eval_features


def statistical_baseline(train: pd.DataFrame, evaluation: pd.DataFrame) -> pd.DataFrame:
    """Apply production-like statistical rules with thresholds fit on train only."""
    _, eval_frame, stats, _, eval_features = _prepared(train, evaluation)
    absolute = eval_frame["amount"].astype(float).abs().to_numpy()
    median = stats["abs_median"]
    mean = stats["abs_mean"]
    std = stats["abs_std"]
    multiple = (absolute >= 5 * median) & (absolute > 10000) if median > 0 else np.zeros(len(absolute), dtype=bool)
    z_outlier = (np.abs((absolute - mean) / std) >= 3) if std > 0 else np.zeros(len(absolute), dtype=bool)
    cat_outlier = np.abs(eval_features["category_zscore"].to_numpy()) >= 3
    reasons: list[list[str]] = [[] for _ in range(len(evaluation))]
    for pos in np.flatnonzero(multiple):
        reasons[pos].append(f"Amount is {absolute[pos] / median:.1f}x the training median transaction size.")
    for pos in np.flatnonzero(z_outlier):
        reasons[pos].append("Amount is a statistical outlier (>=3 training standard deviations from the mean).")
    for pos in np.flatnonzero(cat_outlier):
        reasons[pos].append(f"Amount is unusual for its predicted category (training category z-score {eval_features.iloc[pos]['category_zscore']:.2f}).")
    flags = np.asarray([bool(items) for items in reasons], dtype=bool)
    scores = np.where(flags, 0.5, 0.0)
    return pd.DataFrame({
        "baseline_score": scores,
        "baseline_flag": flags,
        "baseline_reason": ["; ".join(items) for items in reasons],
    }, index=evaluation.index)


def isolation_forest_baseline(
    train: pd.DataFrame,
    evaluation: pd.DataFrame,
    contamination: float = 0.05,
) -> pd.DataFrame:
    """Fit Isolation Forest on train; apply the fitted model to later rows.

    ``baseline_score`` is ``-decision_function``: scikit-learn's decision
    function is larger for normal observations, so negation makes larger
    values more anomalous. The model's native ``baseline_flag`` uses its
    training-fitted contamination threshold. For controlled review budgets,
    callers rank evaluation scores descending with a stable tie-break and take
    exactly top-K; no evaluation labels or score distribution are used to fit
    or calibrate the model.
    """
    if not 0 < contamination <= 0.5:
        raise ValueError("contamination must be in (0, 0.5]")
    if len(evaluation) == 0:
        return pd.DataFrame({"baseline_score": [], "baseline_flag": [], "baseline_reason": []}, index=evaluation.index)
    if len(train) < 2:
        raise ValueError("Isolation Forest requires at least two training rows")
    _, _, _, train_features, eval_features = _prepared(train, evaluation)
    model = IsolationForest(n_estimators=200, contamination=contamination, random_state=42)
    model.fit(train_features.to_numpy())
    score = -model.decision_function(eval_features.to_numpy())
    flags = model.predict(eval_features.to_numpy()) == -1
    return pd.DataFrame({
        "baseline_score": np.round(score.astype(float), 8),
        "baseline_flag": flags,
        "baseline_reason": np.where(flags, "Isolation Forest outlier (threshold fitted on training period)", ""),
    }, index=evaluation.index)
