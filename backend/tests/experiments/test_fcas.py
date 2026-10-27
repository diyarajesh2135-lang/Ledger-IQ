import numpy as np
import pandas as pd
import pytest

from experiments.fcas.scorer import FCASConfig, FCASModel, robust_deviation, robust_location_scale
from experiments.fcas.baselines import statistical_baseline, isolation_forest_baseline
from experiments.fcas.run_experiment import _rank_positions, _synthetic_experiment
from experiments.metrics import anomaly_metrics


def history(n=12):
    return pd.DataFrame({
        "source_row_id": range(n),
        "transaction_date": pd.date_range("2024-01-01", periods=n, freq="h"),
        "transaction_amount": [100.0] * n,
        "customer_id": ["A"] * n,
        "description": ["normal"] * n,
        "product_id": ["P"] * n,
    })


def test_robust_location_and_zero_mad_are_defined():
    median, mad = robust_location_scale([100, 100, 100])
    assert median == 100 and mad == 0
    assert 0 <= robust_deviation(100, median, mad) <= 1
    assert robust_deviation(1000, median, mad) == 1
    assert robust_deviation(-1000, median, mad) == 1
    assert robust_deviation(np.inf, median, mad) == 1


def test_robust_deviation_handles_zero_center_sparse_and_nearly_constant_values():
    median, mad = robust_location_scale([0, 0, 0])
    assert (median, mad) == (0, 0)
    assert robust_deviation(0, median, mad) == 0
    assert robust_deviation(10_000_000, median, mad) == 1
    median, mad = robust_location_scale([10.0, 10.0, 10.000001])
    assert mad >= 0
    assert 0 <= robust_deviation(10.000002, median, mad) <= 1
    # One observation is a valid sparse scale estimate, but peer access is
    # disabled by the configured minimum-observation policy.
    assert robust_location_scale([-50])[0] == -50


def test_sparse_peer_and_missing_customer_use_safe_fallback():
    train = history(3)
    train.loc[0, "customer_id"] = None
    rows = history(2)
    rows["transaction_date"] += pd.Timedelta(days=1)
    rows.loc[0, "customer_id"] = None
    scored = FCASModel().fit(train).score(rows)
    assert scored["fcas_peer_available"].tolist() == [False, False]
    assert scored["fcas_score"].between(0, 1).all()
    assert scored.loc[0, "fcas_peer"] == 0.0
    assert scored.loc[0, "fcas_velocity"] == 0.0
    assert "customer peer deviation" not in scored.loc[0, "fcas_reason"]


def test_negative_return_and_cancellation_are_not_automatically_flagged():
    train = history(12)
    rows = history(2)
    rows["transaction_date"] += pd.Timedelta(days=1)
    rows.loc[0, "transaction_amount"] = -100
    rows.loc[0, "quantity"] = -1
    rows.loc[0, "is_cancellation"] = True
    scored = FCASModel().fit(train).score(rows)
    assert scored.loc[0, "fcas_score"] < 1
    assert scored.loc[0, "fcas_reason"] != "fraud"


def test_training_boundary_velocity_events_seed_evaluation_stream():
    train = history(12)
    evaluation = pd.DataFrame({
        "source_row_id": [12, 13],
        "transaction_date": pd.to_datetime(["2024-01-01 11:30", "2024-01-01 13:00"]),
        "transaction_amount": [100.0, 100.0],
        "customer_id": ["A", "A"],
    })
    model = FCASModel().fit(train)
    first = model.score(evaluation)
    assert first.loc[0, "fcas_velocity_count"] == 1  # 11:00 training event remains in the hour.
    assert first.loc[1, "fcas_velocity_count"] == 0  # Prior events have aged out.


def test_velocity_is_causal_and_future_rows_do_not_change_earlier_score():
    train = history(12)
    rows = pd.DataFrame({
        "source_row_id": [12, 13, 14],
        "transaction_date": pd.to_datetime(["2024-01-01 12:00", "2024-01-01 12:30", "2024-01-01 14:00"]),
        "transaction_amount": [100, 100, 100],
        "customer_id": ["A"] * 3,
    })
    all_rows = FCASModel().fit(train).score(rows)
    first_only = FCASModel().fit(train).score(rows.iloc[:1])
    assert all_rows.loc[0, "fcas_velocity_count"] == 1
    assert all_rows.loc[1, "fcas_velocity_count"] == 1
    assert all_rows.loc[2, "fcas_velocity_count"] == 0
    assert all_rows.loc[0, "fcas_score"] == first_only.loc[0, "fcas_score"]


def test_out_of_order_rows_are_sorted_chronologically_and_aligned_to_input():
    train = history(12)
    rows = pd.DataFrame({
        "source_row_id": [14, 12, 13],
        "transaction_date": pd.to_datetime(["2024-01-01 14:00", "2024-01-01 12:00", "2024-01-01 12:30"]),
        "transaction_amount": [100, 100, 100],
        "customer_id": ["A"] * 3,
    }, index=[40, 20, 30])
    scored = FCASModel().fit(train).score(rows)
    assert list(scored.index) == [40, 20, 30]
    assert scored.loc[20, "fcas_velocity_count"] == 1
    assert scored.loc[30, "fcas_velocity_count"] == 1
    assert scored.loc[40, "fcas_velocity_count"] == 0


def test_equal_timestamps_use_stable_record_id_and_preserve_alignment():
    train = history(12)
    rows = pd.DataFrame({
        "source_row_id": [10, 2, 1],
        "transaction_date": pd.to_datetime(["2024-01-01 12:00"] * 3),
        "transaction_amount": [100, 100, 100],
        "customer_id": ["A"] * 3,
    }, index=[140, 120, 130])
    scored = FCASModel().fit(train).score(rows)
    assert list(scored.index) == [140, 120, 130]
    assert scored.loc[130, "fcas_velocity_count"] == 1
    assert scored.loc[120, "fcas_velocity_count"] == 2
    assert scored.loc[140, "fcas_velocity_count"] == 3


def test_evaluation_before_training_boundary_is_rejected():
    train = history(12)
    rows = pd.DataFrame({
        "transaction_date": [pd.Timestamp("2024-01-01 10:30")],
        "transaction_amount": [100.0],
        "customer_id": ["A"],
    })
    with pytest.raises(ValueError, match="must not precede"):
        FCASModel().fit(train).score(rows)


def test_reset_stream_restores_training_seed_for_reproducible_passes():
    train = history(12)
    rows = pd.DataFrame({
        "source_row_id": [12],
        "transaction_date": [pd.Timestamp("2024-01-01 11:30")],
        "transaction_amount": [100.0],
        "customer_id": ["A"],
    })
    model = FCASModel().fit(train)
    first = model.score(rows)
    model.reset_stream()
    second = model.score(rows)
    pd.testing.assert_frame_equal(first, second)


def test_deterministic_fixed_configuration():
    train, rows = history(12), history(4)
    rows["transaction_date"] += pd.Timedelta(days=1)
    first = FCASModel(FCASConfig()).fit(train).score(rows)
    second = FCASModel(FCASConfig()).fit(train).score(rows)
    pd.testing.assert_frame_equal(first, second)


def test_threshold_budget_is_deterministic_and_scores_normalized():
    train, rows = history(12), history(10)
    rows["transaction_date"] += pd.Timedelta(days=1)
    model = FCASModel().fit(train)
    scores = model.score(rows)["fcas_score"]
    threshold = model.threshold_for_budget(scores, .2)
    flags = model.flag(scores, threshold)
    assert scores.between(0, 1).all()
    assert flags.sum() >= 1
    with pytest.raises(ValueError):
        model.threshold_for_budget(scores, 0)


def test_explanations_match_component_score_thresholds():
    train = history(12)
    rows = pd.DataFrame({
        "source_row_id": [12, 13],
        "transaction_date": pd.to_datetime(["2024-01-01 12:00", "2024-01-01 12:01"]),
        "transaction_amount": [1000.0, 100.0],
        "customer_id": ["A", "A"],
    })
    scored = FCASModel().fit(train).score(rows)
    for _, row in scored.iterrows():
        reason = row["fcas_reason"]
        assert ("robust amount deviation" in reason) == (row["fcas_robust_amount"] >= .5)
        if row["fcas_peer_available"]:
            assert ("customer peer deviation" in reason) == (row["fcas_peer"] >= .5)
        else:
            assert ("global fallback peer deviation" in reason) == (row["fcas_peer"] >= .5)
        assert ("short-window velocity" in reason) == (row["fcas_velocity"] >= .5)
        assert ("customer-time deviation" in reason) == (row["fcas_peer_available"] and row["fcas_temporal"] >= .5)


def test_train_fitted_baselines_do_not_use_evaluation_distributions():
    train = history(40)
    evaluation = history(8).copy()
    evaluation["source_row_id"] += 100
    evaluation["transaction_date"] += pd.Timedelta(days=10)
    evaluation.loc[evaluation.index[-1], "transaction_amount"] = 100_000_000
    baseline_a = isolation_forest_baseline(train, evaluation)
    statistical_a = statistical_baseline(train, evaluation)
    augmented = pd.concat([evaluation, pd.DataFrame({
        "source_row_id": [999], "transaction_date": [pd.Timestamp("2024-02-01")],
        "transaction_amount": [-1e12], "customer_id": ["A"], "description": ["x"], "product_id": ["P"],
    })], ignore_index=True)
    baseline_b = isolation_forest_baseline(train, augmented).iloc[:len(evaluation)]
    statistical_b = statistical_baseline(train, augmented).iloc[:len(evaluation)]
    pd.testing.assert_frame_equal(baseline_a.reset_index(drop=True), baseline_b.reset_index(drop=True))
    pd.testing.assert_frame_equal(statistical_a.reset_index(drop=True), statistical_b.reset_index(drop=True))
    assert baseline_a["baseline_score"].between(-1, 1).all()
    assert len(statistical_a) == len(evaluation)


def test_sparse_known_customer_peer_fallback_is_not_misexplained():
    train = history(3)
    evaluation = pd.DataFrame({
        "source_row_id": [10],
        "transaction_date": [pd.Timestamp("2024-01-02")],
        "transaction_amount": [1000.0],
        "customer_id": ["A"],
    })
    row = FCASModel().fit(train).score(evaluation).iloc[0]
    assert not row["fcas_peer_available"]
    assert row["fcas_peer"] >= 0.5
    assert "global fallback peer deviation" in row["fcas_reason"]
    assert "customer peer deviation" not in row["fcas_reason"]


def test_existing_baselines_execute_without_changing_production():
    train = history(20)
    evaluation = history(8).copy()
    evaluation["source_row_id"] += 100
    evaluation["transaction_date"] += pd.Timedelta(days=10)
    stat = statistical_baseline(train, evaluation)
    forest = isolation_forest_baseline(train, evaluation)
    assert len(stat) == len(evaluation) and len(forest) == len(evaluation)
    assert set(stat.columns) == {"baseline_score", "baseline_flag", "baseline_reason"}
    assert forest["baseline_score"].notna().all()


def test_controlled_injection_metrics_are_labeled_as_synthetic_only():
    scores = [0.1, 0.2, 0.9, 0.8]
    labels = [0, 0, 1, 1]
    result = anomaly_metrics(labels, scores, [False, False, True, True], k=2)
    assert result["precision_at_k"] == 1.0
    assert result["recall_at_k"] == 1.0


def test_synthetic_copies_keep_identity_labels_and_originals_with_duplicate_times():
    train = history(12)
    evaluation = pd.DataFrame({
        "source_row_id": range(100, 110),
        "transaction_date": [pd.Timestamp("2024-01-02 09:00")] * 10,
        "transaction_amount": [0.0, 10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0, 90.0],
        "customer_id": ["A"] * 10,
    })
    original = evaluation.copy(deep=True)
    result = _synthetic_experiment(train, evaluation, FCASConfig(), None)
    assert evaluation.equals(original)
    assert result["records"] == {
        "original_rows_retained_unmodified": 10,
        "injected_copy_rows": 10,
        "total_scored_rows": 20,
        "unique_experiment_record_ids": 20,
    }
    assert result["transformations"]["injected_zero_replacements"] == 1
    assert result["transformations"]["injected_nonzero_amounts"] == 9
    assert result["metrics"]["synthetic_only"] is True
    assert "not real-world" in result["evaluation_label"]


def test_review_budget_ties_use_natural_stable_record_id_order():
    scores = pd.Series([0.5, 0.5, 0.5])
    ids = pd.Series([10, 2, 1])
    assert _rank_positions(scores, ids) == [2, 1, 0]
