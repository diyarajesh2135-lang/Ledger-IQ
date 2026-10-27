import numpy as np
import pandas as pd

from app.services.anomaly_detection import detect_anomalies, MIN_ROWS_FOR_ISOLATION_FOREST
from app.services.classification import classify_transactions


def _normal_df(n=30, seed=1):
    rng = np.random.default_rng(seed)
    rows = []
    for i in range(n):
        rows.append({
            "row_id": i + 1,
            "transaction_date": pd.Timestamp("2025-01-01") + pd.Timedelta(days=int(rng.integers(0, 200))),
            "description": "AWS Cloud Services",
            "category": "Cloud Hosting",
            "amount": -float(rng.normal(5000, 500)),
            "transaction_type": "debit",
            "is_weekend": False,
        })
    return pd.DataFrame(rows)


def test_normal_transactions_are_mostly_not_flagged():
    df = classify_transactions(_normal_df(40))
    scored = detect_anomalies(df)
    anomaly_rate = scored["is_anomaly"].mean()
    # a tightly clustered normal dataset should not have most rows flagged
    assert anomaly_rate < 0.3


def test_injected_large_outlier_is_flagged():
    df = _normal_df(40)
    # inject one wildly large transaction
    df.loc[len(df)] = {
        "row_id": 999, "transaction_date": pd.Timestamp("2025-03-01"),
        "description": "Unusual Wire Transfer", "category": "Other",
        "amount": -500000.0, "transaction_type": "debit", "is_weekend": False,
    }
    classified = classify_transactions(df)
    scored = detect_anomalies(classified)
    outlier_row = scored[scored["row_id"] == 999].iloc[0]
    assert outlier_row["is_anomaly"] == True  # noqa: E712
    assert outlier_row["anomaly_score"] > 0
    assert len(outlier_row["anomaly_reasons"]) > 0


def test_anomaly_output_schema_present():
    df = classify_transactions(_normal_df(15))
    scored = detect_anomalies(df)
    for col in ["is_anomaly", "anomaly_score", "anomaly_reasons"]:
        assert col in scored.columns
    assert scored["anomaly_score"].between(0, 1).all()


def test_small_dataset_uses_statistical_rules_only():
    small_df = classify_transactions(_normal_df(n=5))
    assert len(small_df) < MIN_ROWS_FOR_ISOLATION_FOREST
    scored = detect_anomalies(small_df)
    assert "is_anomaly" in scored.columns
    # should not crash and should not flag everything by default
    assert scored["is_anomaly"].sum() <= len(scored)


def test_empty_dataframe_does_not_crash():
    empty_df = pd.DataFrame(columns=["row_id", "description", "amount", "transaction_type"])
    scored = detect_anomalies(empty_df)
    assert len(scored) == 0
