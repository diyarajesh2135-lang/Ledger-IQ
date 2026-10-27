"""Run the Phase 9C IEEE-CIS supervised experiment on user-provided Kaggle files.

No download, authentication, or access-rule bypass is attempted here.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from experiments.fraud_supervised.pipeline import (
    prepare_labeled_frame,
    select_numeric_features,
    temporal_train_validation_test_split,
    train_compare,
)

RANDOM_STATE = 42
TRAIN_FRACTION = 0.70
VALIDATION_FRACTION = 0.15
REVIEW_BUDGET = 0.01


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if hasattr(value, "item"):
        return _json_safe(value.item())
    if isinstance(value, Path):
        return str(value)
    return value


def run(data_dir: Path, output_dir: Path) -> dict[str, Any]:
    transaction_path = data_dir / "train_transaction.csv"
    identity_path = data_dir / "train_identity.csv"
    missing = [p.name for p in (transaction_path, identity_path) if not p.is_file()]
    if missing:
        raise FileNotFoundError(
            "Missing required, user-authorized Kaggle files: " + ", ".join(missing) + ". "
            "Download IEEE-CIS Fraud Detection from https://www.kaggle.com/competitions/ieee-fraud-detection "
            "after accepting its current access rules; do not share Kaggle credentials or bypass restrictions."
        )

    # Inspect each untouched source table, then perform a validated one-to-one
    # left join through the existing Phase 9A adapter.
    transactions = pd.read_csv(transaction_path, low_memory=False)
    identity = pd.read_csv(identity_path, low_memory=False)
    joined, data_audit = prepare_labeled_frame(transactions, identity)
    splits = temporal_train_validation_test_split(
        joined, train_fraction=TRAIN_FRACTION, validation_fraction=VALIDATION_FRACTION
    )
    features, excluded_nonnumeric = select_numeric_features(splits["train"])
    model_results, predictions = train_compare(
        splits,
        feature_columns=features,
        random_state=RANDOM_STATE,
        review_budget=REVIEW_BUDGET,
    )

    output_dir.mkdir(parents=True, exist_ok=True)
    for name, prediction_frame in predictions.items():
        prediction_frame.to_csv(output_dir / f"test_predictions_{name}.csv", index=False)

    source_hashes = {
        "train_transaction.csv": sha256_file(transaction_path),
        "train_identity.csv": sha256_file(identity_path),
    }
    result = {
        "experiment": "Phase 9C IEEE-CIS supervised fraud detection",
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "data_source": "Kaggle IEEE-CIS Fraud Detection competition files supplied locally by user",
        "source_sha256": source_hashes,
        "real_data_training_executed": True,
        "target": "isFraud; binary confirmed label in labeled competition training files",
        "data_audit": data_audit,
        "split": splits["summary"],
        "feature_policy": {
            "selection_fit_partition": "training only",
            "features": features,
            "excluded_nonnumeric_columns": excluded_nonnumeric,
            "excluded_leakage_columns": ["isFraud", "TransactionID"],
            "relative_time_feature": "TransactionDT is used as a numeric relative offset and chronological ordering key; no calendar date is inferred.",
            "preprocessing": "Median imputation, missingness indicators, and standardization are fitted within each model pipeline on training rows only.",
        },
        "configuration": {
            "random_state": RANDOM_STATE,
            "train_fraction_requested": TRAIN_FRACTION,
            "validation_fraction_requested": VALIDATION_FRACTION,
            "test_fraction_requested": 1 - TRAIN_FRACTION - VALIDATION_FRACTION,
            "operational_review_budget": REVIEW_BUDGET,
            "resampling": "none",
            "class_imbalance": "class_weight=balanced, fit from training labels only",
            "test_threshold_policy": "threshold is chosen from validation probabilities by the fixed review-budget rank and frozen before test evaluation; include all test observations >= that cutoff",
            "models": {
                "logistic_regression": {"C": 1.0, "solver": "liblinear", "max_iter": 300, "class_weight": "balanced", "random_state": RANDOM_STATE},
                "hist_gradient_boosting": {"learning_rate": 0.08, "max_iter": 120, "max_leaf_nodes": 31, "min_samples_leaf": 30, "l2_regularization": 1.0, "class_weight": "balanced", "early_stopping": True, "random_state": RANDOM_STATE},
            },
        },
        "models": model_results,
        "limitations": [
            "TransactionDT is a competition-relative offset, not a real calendar timestamp.",
            "The chronological 70/15/15 split is internal to labeled training data and is not a leaderboard evaluation.",
            "The competition's unlabeled test_transaction.csv is not used for evaluation.",
            "Card/device-related features may encode entity-level associations and can drift; coefficients/metrics are not causal.",
            "Review candidates are not automatic fraud determinations or transaction blocks.",
        ],
    }
    result = _json_safe(result)
    (output_dir / "results.json").write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    manifest = {
        "dataset": "IEEE-CIS Fraud Detection",
        "source_url": "https://www.kaggle.com/competitions/ieee-fraud-detection",
        "real_data_training_executed": True,
        "source_sha256": source_hashes,
        "row_counts": data_audit,
        "split_summary": splits["summary"],
        "feature_columns": features,
        "excluded_nonnumeric_columns": excluded_nonnumeric,
        "experiment_configuration": result["configuration"],
        "output_files": ["results.json", "test_predictions_logistic_regression.csv", "test_predictions_hist_gradient_boosting.csv"],
    }
    (output_dir / "manifest.json").write_text(json.dumps(_json_safe(manifest), indent=2, allow_nan=False) + "\n", encoding="utf-8")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, required=True, help="Directory containing train_transaction.csv and train_identity.csv")
    parser.add_argument("--output-dir", type=Path, default=Path("backend/experiments/results/ieee_cis_phase9c"))
    args = parser.parse_args()
    try:
        result = run(args.data_dir, args.output_dir)
    except (FileNotFoundError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps({
        "output_dir": str(args.output_dir),
        "models": {
            name: {
                "threshold": value["threshold_selection"]["threshold"],
                "test_pr_auc_average_precision": value["test_metrics"]["pr_auc_average_precision"],
                "test_recall_at_operational_threshold": value["test_metrics"]["recall_at_operational_threshold"],
            }
            for name, value in result["models"].items()
        },
    }, indent=2))


if __name__ == "__main__":
    main()
