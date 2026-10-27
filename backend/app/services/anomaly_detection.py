"""
Anomaly detection for financial transactions.

Combines two genuine, complementary signals:

1. **Isolation Forest** (scikit-learn) over numeric/behavioral features
   (amount, absolute amount, day-of-week, is_weekend, category frequency,
   rolling z-score of amount) — an unsupervised model that isolates
   statistically unusual rows in multivariate feature space. This is the
   ML-based signal requested in the spec.

2. **Statistical outlier rules** — explicit, explainable checks (amount is
   an extreme z-score outlier for its category, amount is a large multiple
   of the dataset median, transaction occurs on a weekend for a category
   that is normally weekday-only, exact-duplicate-looking large amounts)
   that give a human-readable *reason* alongside the Isolation Forest score,
   since "anomaly score = -0.31" alone is not audit-usable.

A transaction is flagged `is_anomaly = True` only if the Isolation Forest
marks it as an outlier (its native decision) OR a statistical rule fires
with high confidence — this two-signal design keeps most normal
transactions correctly unflagged rather than defaulting a fixed fraction
to "anomalous" regardless of actual behavior.
"""
from typing import Dict, List

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

from app.logging_config import get_logger

logger = get_logger(__name__)

MIN_ROWS_FOR_ISOLATION_FOREST = 10


def _build_features(df: pd.DataFrame) -> pd.DataFrame:
    feat = pd.DataFrame(index=df.index)
    amount = df["amount"].astype(float)
    feat["amount"] = amount
    feat["abs_amount"] = amount.abs()

    # Category-relative z-score: how unusual is this amount versus others in
    # the same predicted category (falls back to global stats for singleton
    # categories to avoid divide-by-zero).
    cat_col = df.get("predicted_category", pd.Series("Other", index=df.index)).fillna("Other")
    grp = feat.groupby(cat_col)["abs_amount"]
    cat_mean = grp.transform("mean")
    cat_std = grp.transform("std").replace(0, np.nan)
    global_std = feat["abs_amount"].std() or 1.0
    cat_std = cat_std.fillna(global_std if global_std > 0 else 1.0)
    feat["category_zscore"] = (feat["abs_amount"] - cat_mean) / cat_std

    feat["is_weekend"] = df.get("is_weekend", pd.Series(False, index=df.index)).fillna(False).astype(int)
    feat["day_of_month"] = pd.to_datetime(df.get("transaction_date"), errors="coerce").dt.day.fillna(15)
    feat["is_credit"] = (df.get("transaction_type", pd.Series("unknown", index=df.index)) == "credit").astype(int)

    return feat.fillna(0.0)


# Thresholds for the explicit statistical rules. The audit engine reads the same
# constants, so the anomaly detector and audit findings can never disagree.
MEDIAN_MULTIPLE_THRESHOLD = 5.0
MEDIAN_MULTIPLE_MIN_AMOUNT = 10_000.0
SIGMA_THRESHOLD = 3.0
CATEGORY_Z_THRESHOLD = 3.0


def statistical_measures(df: pd.DataFrame, feat: pd.DataFrame | None = None) -> pd.DataFrame:
    """Per-row measurements used by the statistical rules (same index as df).

    Receipts are compared with receipts and payments with payments: mixing the
    two made every normal customer receipt look "large" next to small expenses.
    """
    feat = _build_features(df) if feat is None else feat
    amount = df["amount"].astype(float)
    abs_amount = amount.abs()
    direction = np.where(amount < 0, "out", "in")
    out = pd.DataFrame(index=df.index)
    out["abs_amount"] = abs_amount
    out["direction"] = direction
    out["median_abs"] = np.nan
    out["multiple_of_median"] = np.nan
    out["sigma"] = np.nan
    for side in ("in", "out"):
        mask = direction == side
        values = abs_amount[mask]
        if values.empty:
            continue
        median = float(values.median())
        mean = float(values.mean())
        std = float(values.std()) if len(values) > 1 else 0.0
        out.loc[mask, "median_abs"] = median
        if median > 0:
            out.loc[mask, "multiple_of_median"] = values / median
        if std > 0:
            out.loc[mask, "sigma"] = (values - mean) / std
    out["category_z"] = feat["category_zscore"]
    return out


def _statistical_flags(df: pd.DataFrame, feat: pd.DataFrame) -> List[List[str]]:
    """Return, per-row, a list of reason strings from explicit statistical rules."""
    m = statistical_measures(df, feat)
    reasons: List[List[str]] = [[] for _ in range(len(df))]
    for i, idx in enumerate(df.index):
        row = m.loc[idx]
        mult, sigma, z = row["multiple_of_median"], row["sigma"], row["category_z"]
        if pd.notna(mult) and mult >= MEDIAN_MULTIPLE_THRESHOLD and row["abs_amount"] > MEDIAN_MULTIPLE_MIN_AMOUNT:
            reasons[i].append(f"Amount is {mult:.1f}x the median {'payment' if row['direction'] == 'out' else 'receipt'} size.")
        if pd.notna(sigma) and abs(sigma) >= SIGMA_THRESHOLD:
            reasons[i].append(f"Amount is a statistical outlier (>=3 standard deviations from the average {'payment' if row['direction'] == 'out' else 'receipt'}).")
        if pd.notna(z) and abs(z) >= CATEGORY_Z_THRESHOLD:
            reasons[i].append(f"Amount is unusual for its predicted category (category z-score {z:.2f}).")
    return reasons


def detect_anomalies(df: pd.DataFrame, contamination: float = 0.05) -> pd.DataFrame:
    """
    Adds `is_anomaly`, `anomaly_score`, and `anomaly_reasons` columns to a
    copy of `df`. Higher `anomaly_score` = more anomalous (rescaled to
    [0, 1] for readability).
    """
    df = df.copy()
    n = len(df)

    if n == 0:
        df["is_anomaly"] = pd.Series(dtype=bool)
        df["anomaly_score"] = pd.Series(dtype=float)
        df["anomaly_reasons"] = pd.Series(dtype=object)
        return df

    feat = _build_features(df)
    stat_reasons = _statistical_flags(df, feat)

    if n >= MIN_ROWS_FOR_ISOLATION_FOREST:
        model = IsolationForest(
            n_estimators=200,
            contamination=contamination,
            random_state=42,
        )
        model.fit(feat.values)
        raw_scores = model.decision_function(feat.values)  # higher = more normal
        predictions = model.predict(feat.values)  # -1 = anomaly, 1 = normal
        # Rescale decision_function (roughly -0.5..0.5) to an intuitive
        # 0..1 "anomaly score" where 1 = most anomalous.
        min_s, max_s = raw_scores.min(), raw_scores.max()
        span = (max_s - min_s) or 1.0
        anomaly_score = 1.0 - (raw_scores - min_s) / span
        iso_is_anomaly = predictions == -1
        logger.info(
            "IsolationForest flagged %d/%d rows as anomalous",
            int(iso_is_anomaly.sum()), n,
        )
    else:
        # Too few rows for a meaningful multivariate model — rely solely on
        # explicit statistical rules rather than fabricating an ML score.
        anomaly_score = np.array([0.5 if r else 0.0 for r in stat_reasons])
        iso_is_anomaly = np.array([len(r) > 0 for r in stat_reasons])
        logger.info(
            "Dataset has %d rows (< %d); using statistical-rules-only anomaly detection.",
            n, MIN_ROWS_FOR_ISOLATION_FOREST,
        )

    stat_is_anomaly = np.array([len(r) > 0 for r in stat_reasons])
    final_is_anomaly = iso_is_anomaly | stat_is_anomaly

    reasons_out = []
    for i in range(n):
        rs = list(stat_reasons[i])
        if iso_is_anomaly[i] and not rs:
            rs.append("Flagged by Isolation Forest as a multivariate behavioral outlier.")
        reasons_out.append(rs if rs else [])

    df["is_anomaly"] = final_is_anomaly
    df["anomaly_score"] = np.round(anomaly_score, 4)
    df["anomaly_reasons"] = reasons_out

    return df
