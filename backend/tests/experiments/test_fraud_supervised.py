import numpy as np
import pandas as pd
import pytest

from experiments.fraud_supervised.pipeline import (
    TARGET,
    IDENTIFIER,
    build_models,
    classification_metrics,
    make_preprocessor,
    prepare_labeled_frame,
    select_numeric_features,
    select_validation_threshold,
    temporal_train_validation_test_split,
    train_compare,
)


def schema_fixture(n=120):
    """Small deterministic schema fixture for tests only; never a performance dataset."""
    i = np.arange(n)
    transactions = pd.DataFrame({
        "TransactionID": 10_000 + i,
        "isFraud": (i % 9 == 0).astype(int),
        "TransactionDT": np.repeat(np.arange((n + 3) // 4), 4)[:n].astype(float),
        "TransactionAmt": (i + 1).astype(float),
        "C1": (i % 7).astype(float),
        "ProductCD": np.array(["W", "H", "C", "R"])[i % 4],
    })
    transactions.loc[i % 17 == 0, "TransactionAmt"] = np.nan
    transactions.loc[i % 13 == 0, "C1"] = np.nan
    identity_rows = i % 3 == 0
    identity = pd.DataFrame({
        "TransactionID": transactions.loc[identity_rows, "TransactionID"].to_numpy(),
        "id_01": (i[identity_rows] % 5).astype(float),
        "DeviceType": np.where(i[identity_rows] % 2 == 0, "desktop", "mobile"),
    })
    if len(identity):
        identity.loc[identity.index[0], "id_01"] = np.nan
    return transactions, identity


def prepare_and_split(n=120):
    transactions, identity = schema_fixture(n)
    frame, audit = prepare_labeled_frame(transactions, identity)
    split = temporal_train_validation_test_split(frame)
    return transactions, identity, frame, audit, split


def test_target_validation_rejects_missing_and_non_binary_values():
    transactions, identity = schema_fixture()
    missing = transactions.copy()
    missing.loc[0, "isFraud"] = np.nan
    with pytest.raises(ValueError, match="missing labels"):
        prepare_labeled_frame(missing, identity)
    invalid = transactions.copy()
    invalid.loc[0, "isFraud"] = 2
    with pytest.raises(ValueError, match="binary 0/1"):
        prepare_labeled_frame(invalid, identity)


def test_inspect_then_safe_join_preserves_transaction_rows_and_reports_coverage():
    transactions, identity, frame, audit, _ = prepare_and_split()
    assert audit["transactions"]["rows"] == len(transactions)
    assert audit["identity"]["rows"] == len(identity)
    assert audit["key_relationship"]["matched_transaction_ids"] == len(identity)
    assert audit["key_relationship"]["transactions_without_identity"] == len(transactions) - len(identity)
    assert audit["joined"]["joined_only_after_source_audit"] is True
    assert audit["joined"]["row_count_preserved"] is True
    assert len(frame) == len(transactions)
    assert frame[IDENTIFIER].is_unique
    assert frame.loc[frame["id_01"].isna()].shape[0] > 0


def test_duplicate_keys_are_rejected_before_one_to_one_join():
    transactions, identity = schema_fixture()
    duplicate_identity = pd.concat([identity, identity.iloc[[0]]], ignore_index=True)
    with pytest.raises(ValueError, match="train_identity TransactionID"):
        prepare_labeled_frame(transactions, duplicate_identity)
    duplicate_transaction = pd.concat([transactions, transactions.iloc[[0]]], ignore_index=True)
    with pytest.raises(ValueError, match="train_transaction TransactionID"):
        prepare_labeled_frame(duplicate_transaction, identity)


def test_chronological_split_is_disjoint_and_keeps_equal_time_groups_together():
    _, _, frame, _, split = prepare_and_split()
    parts = [split[name] for name in ("train", "validation", "test")]
    id_sets = [set(part[IDENTIFIER]) for part in parts]
    assert not (id_sets[0] & id_sets[1] or id_sets[0] & id_sets[2] or id_sets[1] & id_sets[2])
    assert sum(map(len, parts)) == len(frame)
    assert parts[0]["TransactionDT"].max() < parts[1]["TransactionDT"].min()
    assert parts[1]["TransactionDT"].max() < parts[2]["TransactionDT"].min()
    assert split["summary"]["relative_time_not_calendar"] is True
    assert split["summary"]["equal_time_groups_split_across_partitions"] is False
    for part in parts:
        assert (part.groupby("TransactionDT")[IDENTIFIER].size() == 4).all()


def test_feature_selection_excludes_target_and_transaction_identifier():
    _, _, _, _, split = prepare_and_split()
    features, excluded = select_numeric_features(split["train"])
    assert "isFraud" not in features
    assert "TransactionID" not in features
    assert "TransactionDT" in features
    assert "ProductCD" in excluded
    assert "DeviceType" in excluded
    assert set(features).issubset(split["train"].columns)


def test_unexpected_target_like_columns_are_rejected_as_leakage():
    _, _, _, _, split = prepare_and_split()
    unsafe = split["train"].copy()
    unsafe["Fraud"] = unsafe[TARGET]
    with pytest.raises(ValueError, match="Target/outcome-like"):
        select_numeric_features(unsafe)


def test_preprocessing_statistics_are_fitted_on_training_rows_only():
    training = pd.DataFrame({"TransactionAmt": [1.0, np.nan, 3.0]})
    validation = pd.DataFrame({"TransactionAmt": [9_999_999.0]})
    preprocessor = make_preprocessor(["TransactionAmt"])
    preprocessor.fit(training)
    imputer = preprocessor.named_transformers_["numeric"].named_steps["imputer"]
    assert imputer.statistics_[0] == 2.0
    transformed = preprocessor.transform(validation)
    assert transformed.shape[0] == 1
    assert np.isfinite(transformed).all()
    # Transforming a later partition cannot alter the already-fitted statistic.
    assert imputer.statistics_[0] == 2.0


def test_class_imbalance_is_counted_and_models_use_training_class_weights():
    _, _, _, _, split = prepare_and_split()
    counts = split["summary"]["class_counts"]["train"]
    assert int(counts["0"]) > int(counts["1"]) > 0
    models = build_models(42)
    assert models["logistic_regression"].class_weight == "balanced"
    assert models["hist_gradient_boosting"].class_weight == "balanced"


def test_validation_threshold_uses_fixed_budget_and_stable_numeric_id_ties():
    result = select_validation_threshold(
        scores=[0.9, 0.8, 0.8, 0.1], identifiers=[10, 2, 1, 3], review_budget=0.5
    )
    assert result["threshold"] == 0.8
    assert result["validation_k"] == 2
    assert result["validation_exact_selected_count"] == 2
    assert result["validation_threshold_inclusive_count"] == 3
    assert result["validation_threshold_tie_count"] == 2


def test_binary_metrics_match_hand_calculated_fixture_values():
    result = classification_metrics([1, 0, 1, 0], [0.9, 0.8, 0.2, 0.1], threshold=0.5)
    assert result["class_counts"] == {"0": 2, "1": 2}
    assert result["confusion_matrix_labels_0_1"] == [[1, 1], [1, 1]]
    assert result["precision"] == 0.5
    assert result["recall"] == 0.5
    assert result["f1"] == 0.5
    assert result["macro_f1"] == 0.5
    assert result["precision_at_operational_threshold"] == 0.5
    assert result["recall_at_operational_threshold"] == 0.5
    assert result["pr_auc_average_precision"] == pytest.approx(5 / 6)
    assert result["roc_auc"] == 0.75
    assert result["brier_score"] == pytest.approx(0.325)


def test_two_models_share_same_test_rows_and_emit_inference_schema_reproducibly():
    _, _, _, _, split = prepare_and_split()
    features, _ = select_numeric_features(split["train"])
    first_results, first_predictions = train_compare(split, features, random_state=42, review_budget=0.1)
    second_results, second_predictions = train_compare(split, features, random_state=42, review_budget=0.1)
    assert set(first_results) == {"logistic_regression", "hist_gradient_boosting"}
    assert set(first_predictions) == set(second_predictions)
    expected_ids = split["test"][IDENTIFIER].tolist()
    for name in first_predictions:
        predictions = first_predictions[name]
        assert predictions[IDENTIFIER].tolist() == expected_ids
        assert {IDENTIFIER, TARGET, "fraud_probability", "decision_threshold", "review_candidate"}.issubset(predictions.columns)
        assert predictions["fraud_probability"].between(0, 1).all()
        assert predictions[TARGET].isin([0, 1]).all()
        assert first_results[name]["threshold_frozen_before_test_evaluation"] is True
        assert first_results[name]["test_metrics"]["rows"] == len(split["test"])
        np.testing.assert_allclose(
            predictions["fraud_probability"].to_numpy(),
            second_predictions[name]["fraud_probability"].to_numpy(),
            rtol=1e-10,
            atol=1e-10,
        )
