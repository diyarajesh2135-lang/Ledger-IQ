"""Leakage-aware supervised experiment utilities for IEEE-CIS Fraud Detection.

This module never downloads data. Inputs must be acquired by the user through
Kaggle under the competition's access terms.
"""
from __future__ import annotations

import math
import time
from typing import Any, Iterable

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    average_precision_score,
    brier_score_loss,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from experiments.adapters.ieee_cis import prepare_train
from experiments.quality import require_columns, target_leakage_columns, validate_binary_target

TRANSACTION_REQUIRED = ("TransactionID", "TransactionDT", "TransactionAmt", "isFraud")
IDENTITY_REQUIRED = ("TransactionID",)
TARGET = "isFraud"
IDENTIFIER = "TransactionID"
TIME_COLUMN = "TransactionDT"


def _python_value(value: Any) -> Any:
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        return float(value)
    if isinstance(value, (np.bool_,)):
        return bool(value)
    if pd.isna(value):
        return None
    return value


def _natural_id_key(value: Any) -> tuple[int, float, str]:
    """Stable numeric ordering for numeric IDs; lexical ordering otherwise."""
    if pd.isna(value):
        return (2, 0.0, "")
    text = str(value)
    try:
        number = float(value)
    except (TypeError, ValueError):
        return (1, 0.0, text)
    if math.isfinite(number):
        return (0, number, text)
    return (1, 0.0, text)


def _counts(series: pd.Series) -> dict[str, int]:
    return {str(_python_value(key)): int(value) for key, value in series.value_counts(dropna=False).items()}


def inspect_raw_tables(
    transactions: pd.DataFrame,
    identity: pd.DataFrame,
) -> dict[str, Any]:
    """Audit each source table before joining; report structure, keys and missingness."""
    require_columns(transactions, TRANSACTION_REQUIRED, "IEEE-CIS train_transaction")
    require_columns(identity, IDENTITY_REQUIRED, "IEEE-CIS train_identity")
    if TARGET in identity.columns:
        raise ValueError("isFraud must not appear in the identity table")
    if not transactions.columns.is_unique or not identity.columns.is_unique:
        raise ValueError("Source tables must have unique column names")

    txn_ids = transactions[IDENTIFIER]
    identity_ids = identity[IDENTIFIER]
    transaction_id_set = set(txn_ids.dropna().tolist())
    identity_id_set = set(identity_ids.dropna().tolist())
    target = transactions[TARGET]
    target_counts = _counts(target)
    intersection = len(transaction_id_set & identity_id_set)
    numeric_target = pd.to_numeric(target, errors="coerce")
    target_prevalence = (
        float(numeric_target.mean())
        if len(target) and numeric_target.notna().all()
        else None
    )
    return {
        "transactions": {
            "rows": int(len(transactions)),
            "columns": int(len(transactions.columns)),
            "column_names": [str(c) for c in transactions.columns],
            "duplicate_full_rows": int(transactions.duplicated().sum()),
            "duplicate_transaction_ids": int(txn_ids.duplicated().sum()),
            "null_transaction_ids": int(txn_ids.isna().sum()),
            "missing_value_counts": {str(k): int(v) for k, v in transactions.isna().sum().items() if int(v)},
            "target_counts_including_missing": target_counts,
            "target_missing": int(target.isna().sum()),
            "target_prevalence": target_prevalence,
            "transaction_dt_min": _python_value(pd.to_numeric(transactions[TIME_COLUMN], errors="coerce").min()),
            "transaction_dt_max": _python_value(pd.to_numeric(transactions[TIME_COLUMN], errors="coerce").max()),
        },
        "identity": {
            "rows": int(len(identity)),
            "columns": int(len(identity.columns)),
            "column_names": [str(c) for c in identity.columns],
            "duplicate_full_rows": int(identity.duplicated().sum()),
            "duplicate_transaction_ids": int(identity_ids.duplicated().sum()),
            "null_transaction_ids": int(identity_ids.isna().sum()),
            "missing_value_counts": {str(k): int(v) for k, v in identity.isna().sum().items() if int(v)},
        },
        "key_relationship": {
            "distinct_transaction_ids": len(transaction_id_set),
            "distinct_identity_transaction_ids": len(identity_id_set),
            "matched_transaction_ids": intersection,
            "transactions_without_identity": len(transaction_id_set - identity_id_set),
            "identity_ids_without_transaction": len(identity_id_set - transaction_id_set),
            "planned_join": "left one-to-one on TransactionID after uniqueness validation; unmatched transaction identity fields remain missing",
        },
    }


def prepare_labeled_frame(
    transactions: pd.DataFrame,
    identity: pd.DataFrame,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Validate and join transaction/identity tables without multiplying rows."""
    audit = inspect_raw_tables(transactions, identity)
    if transactions[IDENTIFIER].isna().any() or transactions[IDENTIFIER].duplicated().any():
        raise ValueError("train_transaction TransactionID must be non-null and unique")
    if identity[IDENTIFIER].isna().any() or identity[IDENTIFIER].duplicated().any():
        raise ValueError("train_identity TransactionID must be non-null and unique")
    if transactions[TARGET].isna().any():
        raise ValueError("isFraud target must not contain missing labels")
    validate_binary_target(transactions[TARGET], TARGET)
    dt = pd.to_numeric(transactions[TIME_COLUMN], errors="coerce")
    if dt.isna().any() or not np.isfinite(dt.to_numpy(dtype=float)).all():
        raise ValueError("TransactionDT must be finite numeric relative-time values")
    if not pd.api.types.is_numeric_dtype(transactions["TransactionAmt"]):
        raise ValueError("TransactionAmt must be numeric")
    leakage = target_leakage_columns(
        list(transactions.columns) + [c for c in identity.columns if c != IDENTIFIER], TARGET
    )
    if leakage:
        raise ValueError(f"Unexpected target/outcome-like source columns: {leakage}")

    # Reuse the Phase 9A adapter's validated one-to-one left join. Inspect both
    # original tables above before making this join; the target stays in train.
    transactions = transactions.copy()
    transactions[TIME_COLUMN] = dt.astype(float)
    adapted = prepare_train(transactions, identity)
    frame = adapted.data
    if len(frame) != len(transactions):
        raise AssertionError("Identity join changed the transaction row count")
    if frame[IDENTIFIER].duplicated().any():
        raise AssertionError("Identity join introduced duplicate TransactionID values")
    audit["joined"] = {
        "rows": int(len(frame)),
        "columns": int(len(frame.columns)),
        "row_count_preserved": len(frame) == len(transactions),
        "missing_value_counts": {str(k): int(v) for k, v in frame.isna().sum().items() if int(v)},
        "joined_only_after_source_audit": True,
    }
    return frame, audit


def temporal_train_validation_test_split(
    frame: pd.DataFrame,
    train_fraction: float = 0.70,
    validation_fraction: float = 0.15,
) -> dict[str, Any]:
    """Split on whole TransactionDT groups in ascending relative-time order.

    TransactionDT is used only as a competition-relative ordering/feature; no
    calendar timestamp is fabricated. TransactionID is only a stable tie-break
    and is excluded from model features.
    """
    if not (0 < train_fraction < 1 and 0 < validation_fraction < 1 and train_fraction + validation_fraction < 1):
        raise ValueError("train_fraction and validation_fraction must be positive and sum to less than one")
    require_columns(frame, [IDENTIFIER, TIME_COLUMN, TARGET], "joined IEEE-CIS frame")
    dt = pd.to_numeric(frame[TIME_COLUMN], errors="coerce")
    if dt.isna().any() or not np.isfinite(dt.to_numpy(dtype=float)).all():
        raise ValueError("TransactionDT must be finite numeric relative-time values")
    if frame[IDENTIFIER].isna().any() or frame[IDENTIFIER].duplicated().any():
        raise ValueError("TransactionID must be non-null and unique before splitting")
    if frame[TARGET].isna().any():
        raise ValueError("Target labels must be complete before splitting")
    validate_binary_target(frame[TARGET], TARGET)

    ordered = frame.assign(__phase9c_dt=dt.to_numpy()).sort_values(
        ["__phase9c_dt", IDENTIFIER], kind="mergesort"
    )
    group_counts = ordered.groupby("__phase9c_dt", sort=True, observed=True).size()
    if len(group_counts) < 3:
        raise ValueError("At least three distinct TransactionDT groups are required for a temporal 3-way split")
    cumulative = group_counts.cumsum().to_numpy()
    group_times = group_counts.index.to_numpy()
    n = len(ordered)
    # Choose whole-time-group boundaries nearest to the requested row fractions,
    # while reserving at least one distinct time group for each later split.
    first_candidates = np.arange(0, len(group_counts) - 2)
    first_group = int(first_candidates[np.abs(cumulative[first_candidates] - n * train_fraction).argmin()])
    second_candidates = np.arange(first_group + 1, len(group_counts) - 1)
    target_second = n * (train_fraction + validation_fraction)
    second_group = int(second_candidates[np.abs(cumulative[second_candidates] - target_second).argmin()])
    first_cut = group_times[first_group]
    second_cut = group_times[second_group]
    sorted_dt = ordered["__phase9c_dt"]
    train = ordered.loc[sorted_dt <= first_cut].drop(columns="__phase9c_dt").copy()
    validation = ordered.loc[(sorted_dt > first_cut) & (sorted_dt <= second_cut)].drop(columns="__phase9c_dt").copy()
    test = ordered.loc[sorted_dt > second_cut].drop(columns="__phase9c_dt").copy()
    if min(len(train), len(validation), len(test)) == 0:
        raise AssertionError("Temporal split produced an empty partition")
    if not (
        train[TIME_COLUMN].max() < validation[TIME_COLUMN].min()
        and validation[TIME_COLUMN].max() < test[TIME_COLUMN].min()
    ):
        raise AssertionError("Chronological split boundaries overlap or are out of order")
    ids = [set(part[IDENTIFIER].tolist()) for part in (train, validation, test)]
    if ids[0] & ids[1] or ids[0] & ids[2] or ids[1] & ids[2]:
        raise AssertionError("TransactionID overlap across split partitions")
    return {
        "train": train,
        "validation": validation,
        "test": test,
        "summary": {
            "strategy": "chronological TransactionDT split on whole equal-time groups; TransactionID is a stable tie-break only",
            "relative_time_not_calendar": True,
            "requested_fractions": {"train": train_fraction, "validation": validation_fraction, "test": 1 - train_fraction - validation_fraction},
            "actual_rows": {"train": len(train), "validation": len(validation), "test": len(test)},
            "actual_fractions": {"train": len(train) / n, "validation": len(validation) / n, "test": len(test) / n},
            "time_bounds": {
                "train": [float(train[TIME_COLUMN].min()), float(train[TIME_COLUMN].max())],
                "validation": [float(validation[TIME_COLUMN].min()), float(validation[TIME_COLUMN].max())],
                "test": [float(test[TIME_COLUMN].min()), float(test[TIME_COLUMN].max())],
            },
            "class_counts": {name: _counts(part[TARGET]) for name, part in (("train", train), ("validation", validation), ("test", test))},
            "identifier_disjoint": True,
            "equal_time_groups_split_across_partitions": False,
        },
    }


def select_numeric_features(training_frame: pd.DataFrame) -> tuple[list[str], list[str]]:
    """Select numeric features using training partition schema only."""
    suspicious = target_leakage_columns(training_frame.columns, TARGET)
    if suspicious:
        raise ValueError(f"Target/outcome-like columns cannot be features: {suspicious}")
    excluded = {TARGET, IDENTIFIER}
    numeric = [
        str(c) for c in training_frame.select_dtypes(include=["number", "bool"]).columns
        if c not in excluded
    ]
    if not numeric:
        raise ValueError("No numeric training features remain after excluding target and TransactionID")
    nonnumeric = [str(c) for c in training_frame.columns if c not in excluded and c not in numeric]
    return numeric, nonnumeric


def make_preprocessor(feature_columns: Iterable[str]) -> ColumnTransformer:
    columns = list(feature_columns)
    if not columns:
        raise ValueError("feature_columns cannot be empty")
    numeric_pipe = Pipeline([
        ("imputer", SimpleImputer(strategy="median", add_indicator=True, keep_empty_features=True)),
        ("scaler", StandardScaler()),
    ])
    return ColumnTransformer(
        [("numeric", numeric_pipe, columns)],
        remainder="drop",
        verbose_feature_names_out=True,
    )


def build_models(random_state: int = 42) -> dict[str, Any]:
    """Two bounded-cost, deterministic supervised comparators."""
    return {
        "logistic_regression": LogisticRegression(
            C=1.0, class_weight="balanced", solver="liblinear", max_iter=300,
            random_state=random_state,
        ),
        "hist_gradient_boosting": HistGradientBoostingClassifier(
            learning_rate=0.08, max_iter=120, max_leaf_nodes=31,
            min_samples_leaf=30, l2_regularization=1.0,
            class_weight="balanced", early_stopping=True,
            random_state=random_state,
        ),
    }


def select_validation_threshold(
    scores: Iterable[float], identifiers: Iterable[Any], review_budget: float = 0.01
) -> dict[str, Any]:
    """Choose a validation-only probability cutoff for the fixed review budget.

    The exact validation queue uses stable identifier tie-breaking. The scalar
    threshold is frozen for test evaluation; all scores equal to that threshold
    are then included and the resulting test volume is reported.
    """
    values = np.asarray(list(scores), dtype=float)
    ids = list(identifiers)
    if len(values) == 0 or len(values) != len(ids):
        raise ValueError("scores and identifiers must have the same non-zero length")
    if not np.isfinite(values).all() or ((values < 0) | (values > 1)).any():
        raise ValueError("scores must be finite probabilities in [0, 1]")
    if not 0 < review_budget <= 1:
        raise ValueError("review_budget must be in (0, 1]")
    k = max(1, int(math.ceil(len(values) * review_budget)))
    order = sorted(range(len(values)), key=lambda i: (-values[i], _natural_id_key(ids[i]), i))
    selected = order[:k]
    threshold = float(values[order[k - 1]])
    ties = int(np.count_nonzero(values == threshold))
    return {
        "threshold": threshold,
        "review_budget": float(review_budget),
        "validation_k": k,
        "validation_exact_selected_count": len(selected),
        "validation_threshold_inclusive_count": int(np.count_nonzero(values >= threshold)),
        "validation_threshold_tie_count": ties,
        "selection_policy": "validation scores only: descending probability, stable TransactionID tie-break; freeze kth score as scalar threshold; include all threshold ties when evaluating test",
    }


def _calibration_bins(y_true: np.ndarray, scores: np.ndarray, bins: int = 10) -> list[dict[str, Any]]:
    bucket = np.minimum((scores * bins).astype(int), bins - 1)
    result = []
    for i in range(bins):
        mask = bucket == i
        if mask.any():
            result.append({
                "bin_lower": i / bins,
                "bin_upper": (i + 1) / bins,
                "count": int(mask.sum()),
                "mean_probability": float(scores[mask].mean()),
                "observed_positive_rate": float(y_true[mask].mean()),
            })
    return result


def classification_metrics(
    y_true: Iterable[int], scores: Iterable[float], threshold: float
) -> dict[str, Any]:
    y = np.asarray(list(y_true), dtype=int)
    probability = np.asarray(list(scores), dtype=float)
    if len(y) == 0 or len(y) != len(probability):
        raise ValueError("y_true and scores must have the same non-zero length")
    if not np.isin(y, [0, 1]).all():
        raise ValueError("y_true must contain only 0/1 labels")
    if not np.isfinite(probability).all() or ((probability < 0) | (probability > 1)).any():
        raise ValueError("scores must be finite probabilities in [0, 1]")
    pred = (probability >= threshold).astype(int)
    matrix = confusion_matrix(y, pred, labels=[0, 1])
    both_classes = len(np.unique(y)) == 2
    return {
        "rows": int(len(y)),
        "class_counts": {"0": int((y == 0).sum()), "1": int((y == 1).sum())},
        "positive_prevalence": float(y.mean()),
        "decision_threshold": float(threshold),
        "threshold_flagged_count": int(pred.sum()),
        "threshold_flagged_fraction": float(pred.mean()),
        "precision": float(precision_score(y, pred, zero_division=0)),
        "recall": float(recall_score(y, pred, zero_division=0)),
        "f1": float(f1_score(y, pred, zero_division=0)),
        "macro_f1": float(f1_score(y, pred, average="macro", labels=[0, 1], zero_division=0)),
        "precision_at_operational_threshold": float(precision_score(y, pred, zero_division=0)),
        "recall_at_operational_threshold": float(recall_score(y, pred, zero_division=0)),
        "confusion_matrix_labels_0_1": matrix.tolist(),
        "pr_auc_average_precision": float(average_precision_score(y, probability)) if both_classes else None,
        "roc_auc": float(roc_auc_score(y, probability)) if both_classes else None,
        "brier_score": float(brier_score_loss(y, probability)),
        "calibration_bins": _calibration_bins(y, probability),
        "positive_class": 1,
    }


def train_compare(
    splits: dict[str, Any],
    feature_columns: list[str],
    random_state: int = 42,
    review_budget: float = 0.01,
) -> tuple[dict[str, Any], dict[str, pd.DataFrame]]:
    """Fit both models on training only; freeze cutoffs on validation; score test once."""
    train = splits["train"]
    validation = splits["validation"]
    test = splits["test"]
    forbidden = {TARGET, IDENTIFIER}
    if forbidden & set(feature_columns):
        raise ValueError("Target and TransactionID must never be included in model features")
    for name, part in (("train", train), ("validation", validation), ("test", test)):
        missing = sorted(set(feature_columns) - set(part.columns))
        if missing:
            raise ValueError(f"{name} partition lacks selected training features: {missing}")
    results: dict[str, Any] = {}
    prediction_frames: dict[str, pd.DataFrame] = {}
    for name, estimator in build_models(random_state).items():
        model = Pipeline([
            ("preprocessor", make_preprocessor(feature_columns)),
            ("model", estimator),
        ])
        x_train = train[feature_columns].replace([np.inf, -np.inf], np.nan)
        x_validation = validation[feature_columns].replace([np.inf, -np.inf], np.nan)
        x_test = test[feature_columns].replace([np.inf, -np.inf], np.nan)
        start = time.perf_counter()
        model.fit(x_train, train[TARGET].astype(int))
        training_seconds = time.perf_counter() - start

        start = time.perf_counter()
        validation_scores = model.predict_proba(x_validation)[:, 1]
        validation_seconds = time.perf_counter() - start
        cutoff = select_validation_threshold(
            validation_scores, validation[IDENTIFIER].tolist(), review_budget
        )

        start = time.perf_counter()
        test_scores = model.predict_proba(x_test)[:, 1]
        inference_seconds = time.perf_counter() - start
        test_metrics = classification_metrics(test[TARGET].astype(int), test_scores, cutoff["threshold"])
        validation_metrics = classification_metrics(
            validation[TARGET].astype(int), validation_scores, cutoff["threshold"]
        )
        predictions = pd.DataFrame({
            IDENTIFIER: test[IDENTIFIER].to_numpy(),
            TARGET: test[TARGET].astype(int).to_numpy(),
            "fraud_probability": test_scores,
            "decision_threshold": cutoff["threshold"],
            "review_candidate": test_scores >= cutoff["threshold"],
        })
        prediction_frames[name] = predictions
        model_result: dict[str, Any] = {
            "model": name,
            "hyperparameters": estimator.get_params(deep=False),
            "feature_count": len(feature_columns),
            "class_weighting": "balanced; no resampling",
            "threshold_selection": cutoff,
            "validation_metrics_at_frozen_threshold": validation_metrics,
            "test_metrics": test_metrics,
            "training_seconds": float(training_seconds),
            "validation_inference_seconds": float(validation_seconds),
            "test_inference_seconds": float(inference_seconds),
            "threshold_frozen_before_test_evaluation": True,
        }
        if name == "logistic_regression":
            transformed_names = model.named_steps["preprocessor"].get_feature_names_out()
            coefficients = model.named_steps["model"].coef_[0]
            order = np.argsort(coefficients)
            model_result["linear_coefficients_standardized"] = {
                "most_negative": [
                    {"feature": str(transformed_names[i]), "coefficient": float(coefficients[i])}
                    for i in order[:10]
                ],
                "most_positive": [
                    {"feature": str(transformed_names[i]), "coefficient": float(coefficients[i])}
                    for i in order[-10:][::-1]
                ],
                "interpretation": "Logistic linear coefficients on train-standardized, imputed features; association, not causation.",
            }
        results[name] = model_result
    return results, prediction_frames
