"""Run Phase 9B.1's leakage-controlled FCAS experiment on UCI Online Retail.

The primary FCAS weights are unchanged from Phase 9B. Alternative weights are
predefined sensitivity probes only; no holdout result is used to select a
configuration. No fraud labels exist in this dataset.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import time

try:  # Unix-only; peak memory is not recorded on Windows
    import resource
except ImportError:  # pragma: no cover - platform dependent
    resource = None
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

from .scorer import FCASConfig, FCASModel
from .baselines import statistical_baseline, isolation_forest_baseline
from experiments.metrics import anomaly_metrics

SEED = 42
REVIEW_BUDGETS = (0.01, 0.05, 0.10)
# Fixed before this holdout analysis. The original Phase 9B weights remain
# primary; these alternatives are descriptive stability probes, not candidates
# selected by their holdout metrics.
SENSITIVITY_CONFIGS = {
    "primary_phase9b": (0.40, 0.30, 0.20, 0.10),
    "amount_heavy": (0.55, 0.20, 0.15, 0.10),
    "equal_components": (0.25, 0.25, 0.25, 0.25),
    "context_heavy": (0.30, 0.35, 0.25, 0.10),
}


def distribution(series):
    s = pd.Series(series).astype(float)
    return {str(k): float(v) for k, v in s.quantile([0, .25, .5, .75, .95, .99, 1]).to_dict().items()}


def budget_report(scores, budget=.05):
    values = pd.Series(scores, dtype=float)
    s = values.sort_values(ascending=False, kind="mergesort")
    k = max(1, int(np.ceil(len(s) * budget))) if len(s) else 0
    threshold = float(s.iloc[k - 1]) if k else 1.0
    threshold_count = int((values >= threshold).sum()) if len(s) else 0
    return {
        "budget": budget,
        "k": k,
        "threshold": threshold,
        "review_selected_count": k,
        "review_selected_percentage": float(k / len(s) * 100) if len(s) else 0.0,
        "threshold_tie_count": threshold_count,
        "selection_policy": "exact top-K by descending score with stable record-ID tie-break; threshold alone may select more due to ties",
    }


def _rank_positions(scores: pd.Series, identifiers: pd.Series) -> list[int]:
    def natural_key(value):
        text = str(value)
        try:
            numeric = float(value)
        except (TypeError, ValueError):
            return (1, 0.0, text)
        if np.isfinite(numeric):
            return (0, numeric, text)
        return (1, 0.0, text)

    frame = pd.DataFrame({
        "score": np.asarray(scores, dtype=float),
        "identifier": identifiers.astype(str).to_numpy(),
        "ordinal": np.arange(len(scores)),
    })
    frame["identifier_sort"] = frame["identifier"].map(natural_key)
    ranked = frame.sort_values(["score", "identifier_sort", "ordinal"], ascending=[False, True, True], kind="mergesort")
    return ranked["ordinal"].astype(int).tolist()


def _top_ids(scores: pd.Series, identifiers: pd.Series, budget: float) -> list[str]:
    k = max(1, int(np.ceil(len(scores) * budget))) if len(scores) else 0
    order = _rank_positions(scores, identifiers)
    return identifiers.astype(str).iloc[order[:k]].tolist()


def evaluate_stability(scored, dates, budget=.05):
    frame = pd.DataFrame({"date": pd.to_datetime(dates), "score": np.asarray(scored)})
    frame["period"] = frame["date"].dt.to_period("Q").astype(str)
    return {
        period: {"rows": len(group), **budget_report(group["score"], budget)}
        for period, group in frame.groupby("period", sort=True)
    }


def _fcas_with_config(train, evaluation, weights):
    config = FCASConfig(
        robust_weight=weights[0], peer_weight=weights[1],
        velocity_weight=weights[2], temporal_weight=weights[3],
    )
    model = FCASModel(config).fit(train)
    model.reset_stream()
    scored = model.score(evaluation)
    return model, scored


def _sensitivity(train, evaluation, primary_scores, identifiers):
    outputs = {"procedure": "Four configurations fixed before inspecting this holdout: original Phase 9B weights plus three plausible alternatives; no configuration is selected or promoted using these results.",
               "primary_configuration": "primary_phase9b", "configurations": {}}
    primary_top = {str(b): set(_top_ids(primary_scores, identifiers, b)) for b in REVIEW_BUDGETS}
    for name, weights in SENSITIVITY_CONFIGS.items():
        if name == "primary_phase9b":
            scores = primary_scores
            elapsed = 0.0
        else:
            start = time.perf_counter()
            _, scores_frame = _fcas_with_config(train, evaluation, weights)
            elapsed = time.perf_counter() - start
            scores = scores_frame["fcas_score"]
        rho = spearmanr(primary_scores.to_numpy(), scores.to_numpy()).statistic if len(scores) > 1 else 1.0
        topk = {}
        for budget in REVIEW_BUDGETS:
            other = set(_top_ids(scores, identifiers, budget))
            base = primary_top[str(budget)]
            intersection = len(base & other)
            union = len(base | other)
            topk[str(budget)] = {
                "k": len(base),
                "overlap_count": intersection,
                "jaccard": float(intersection / union) if union else 1.0,
                "overlap_fraction_of_k": float(intersection / len(base)) if base else 1.0,
            }
        outputs["configurations"][name] = {
            "weights": dict(zip(("robust_amount", "peer", "velocity", "temporal"), weights)),
            "score_distribution": distribution(scores),
            "spearman_vs_primary": None if pd.isna(rho) else float(rho),
            "top_k_overlap_vs_primary": topk,
            "review_volume": {str(b): budget_report(scores, b) for b in REVIEW_BUDGETS},
            "scoring_wall_seconds": float(elapsed),
        }
    return outputs


def _synthetic_experiment(train, evaluation, cfg, out_ids):
    # First take an explicit reproducible sample of original held-out rows.
    sample_n = min(2000, len(evaluation))
    sample = evaluation.sample(n=sample_n, random_state=SEED).copy()
    sample["source_row_id"] = sample["source_row_id"].astype(str)
    sample["experiment_record_id"] = "original:" + sample["source_row_id"]
    sample["is_injected"] = False
    sample = sample.sort_values(["transaction_date", "source_row_id"], kind="mergesort").reset_index(drop=True)

    # Perturbed rows are new copies; the sampled originals remain unchanged.
    injected_n = min(100, len(sample))
    injected = sample.iloc[:injected_n].copy()
    original_amounts = pd.to_numeric(injected["transaction_amount"], errors="coerce")
    zero_mask = original_amounts.abs().eq(0)
    injected["transaction_amount"] = np.where(zero_mask, 1000.0, original_amounts * 8.0)
    injected["experiment_record_id"] = "injected:" + injected["source_row_id"]
    injected["is_injected"] = True
    synthetic = pd.concat([sample, injected], ignore_index=True)
    synthetic["__customer_sort"] = synthetic["customer_id"].map(lambda x: "" if pd.isna(x) else str(x).strip())
    synthetic = synthetic.sort_values(
        ["transaction_date", "__customer_sort", "experiment_record_id"], kind="mergesort"
    ).reset_index(drop=True)
    if not synthetic["experiment_record_id"].is_unique:
        raise AssertionError("Synthetic experiment record IDs must be unique")
    # Each source identity has exactly one unmodified original; injected rows
    # preserve that identity separately and have a distinct experimental ID.
    expected_originals = evaluation.assign(
        __source_id=evaluation["source_row_id"].astype(str)
    ).set_index("__source_id").loc[sample["source_row_id"], "transaction_amount"].reset_index(drop=True)
    if not sample["transaction_amount"].reset_index(drop=True).equals(expected_originals):
        raise AssertionError("Synthetic setup unexpectedly altered sampled originals")

    model = FCASModel(cfg).fit(train)
    model.reset_stream()
    scored = model.score(synthetic)["fcas_score"]
    k = max(1, int(np.ceil(len(synthetic) * cfg.review_budget)))
    selected = set(_top_ids(scored, synthetic["experiment_record_id"], cfg.review_budget))
    flags = synthetic["experiment_record_id"].isin(selected).to_numpy()
    labels = synthetic["is_injected"].astype(int).to_numpy()
    metrics = anomaly_metrics(labels, scored, flags, k=None)
    top_indices = _rank_positions(scored, synthetic["experiment_record_id"])[:k]
    metrics["precision_at_k"] = float(labels[top_indices].mean()) if k else 0.0
    metrics["recall_at_k"] = float(labels[top_indices].sum() / max(1, labels.sum())) if k else 0.0
    metrics["k"] = k
    metrics["synthetic_only"] = True
    return {
        "evaluation_label": "synthetic perturbation metrics only; not real-world fraud-detection performance",
        "sampling": {"original_sample_rows": int(sample_n), "seed": SEED, "sample_method": "pandas DataFrame.sample(random_state=42), then stable chronological ordering"},
        "records": {"original_rows_retained_unmodified": int(len(sample)), "injected_copy_rows": int(synthetic["is_injected"].sum()), "total_scored_rows": int(len(synthetic)), "unique_experiment_record_ids": int(synthetic["experiment_record_id"].nunique())},
        "transformations": {
            "method": "For the first up-to-100 chronologically ordered sampled originals, create a separate copy; multiply nonzero transaction_amount by 8; replace exactly-zero amount with 1000.0.",
            "multiplier": 8.0,
            "zero_replacement_amount": 1000.0,
            "injected_nonzero_amounts": int((~zero_mask).sum()),
            "injected_zero_replacements": int(zero_mask.sum()),
            "source_originals_modified": 0,
            "ground_truth": "is_injected is set directly on copied rows before concatenation; no positional tail assignment is used.",
        },
        "ordering": "timestamp, normalized customer ID, then unique experiment_record_id; FCAS also enforces chronological streaming and preserves scores by unique DataFrame index.",
        "metrics": metrics,
    }


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run(source: Path, output_dir: Path):
    start = time.perf_counter()
    df = pd.read_csv(source, parse_dates=["transaction_date"])
    if "source_row_id" not in df:
        df["source_row_id"] = np.arange(len(df), dtype=np.int64)
    eligible = df[df["transaction_date"].notna() & df["transaction_amount"].notna()].copy()
    eligible = eligible.sort_values(["transaction_date", "source_row_id"], kind="mergesort").reset_index(drop=True)
    split = int(len(eligible) * .60)
    train, evaluation = eligible.iloc[:split].copy(), eligible.iloc[split:].copy()
    if len(train) == 0 or len(evaluation) == 0:
        raise ValueError("Chronological 60/40 split requires non-empty training and evaluation periods")

    cfg = FCASConfig()
    primary_start = time.perf_counter()
    model, fcas = _fcas_with_config(
        train, evaluation,
        (cfg.robust_weight, cfg.peer_weight, cfg.velocity_weight, cfg.temporal_weight),
    )
    primary_seconds = time.perf_counter() - primary_start
    fcas_scores = fcas["fcas_score"]
    stat = statistical_baseline(train, evaluation)
    forest = isolation_forest_baseline(train, evaluation)
    identifiers = evaluation["source_row_id"].astype(str)

    result = {
        "experiment": "phase9b1_fcas_uci_online_retail",
        "seed": SEED,
        "environment": {"python": platform.python_version(), "platform": platform.platform(), "numpy": np.__version__, "pandas": pd.__version__},
        "dataset": {
            "source_file": source.name,
            "source_sha256": _sha256(source),
            "source_rows": int(len(df)),
            "eligible_rows": int(len(eligible)),
            "train_rows": int(len(train)),
            "evaluation_rows": int(len(evaluation)),
            "excluded_rows": int(len(df) - len(eligible)),
            "exclusion_rule": "missing transaction_date or transaction_amount only",
            "split": "first 60% of eligible rows after stable chronological sorting; final 40% chronological holdout",
            "training_start": str(train["transaction_date"].min()),
            "training_end": str(train["transaction_date"].max()),
            "evaluation_start": str(evaluation["transaction_date"].min()),
            "evaluation_end": str(evaluation["transaction_date"].max()),
            "no_fraud_labels": True,
        },
        "fcas_configuration": cfg.to_dict(),
        "feature_availability": {
            "amount": "all eligible rows; robust center/MAD fit on training period",
            "customer_peer": "known customer with >=5 non-missing historical amounts; known sparse customers use global robust amount fallback; missing customer IDs receive zero peer component",
            "velocity": "known customer only; final training-period events inside the trailing window seed the evaluation stream",
            "temporal": "customer median hour with >=5 non-missing historical amounts",
            "tie_order": "transaction timestamp, stable source_row_id; synthetic records use unique experiment_record_id",
        },
        "fcas": {
            "distribution": distribution(fcas_scores),
            "review_budget": budget_report(fcas_scores, cfg.review_budget),
            "stability_by_quarter": evaluate_stability(fcas_scores, evaluation["transaction_date"], cfg.review_budget),
            "scoring_wall_seconds": float(primary_seconds),
        },
        "experimental_statistical_baseline": {
            "distribution": distribution(stat["baseline_score"]),
            "review_budget": budget_report(stat["baseline_score"], cfg.review_budget),
            "native_training_rule_flags": int(stat["baseline_flag"].sum()),
            "protocol": "Production-shaped statistical rules; median, mean, standard deviation, and category feature statistics estimated on training rows only and applied unchanged to holdout.",
            "difference_from_production": "Production detect_anomalies computes rule thresholds and category features from its input batch. This experimental variant freezes training-only statistics to avoid using holdout distributions; production API/behavior is unchanged.",
        },
        "experimental_isolation_forest_baseline": {
            "distribution": distribution(forest["baseline_score"]),
            "review_budget": budget_report(forest["baseline_score"], cfg.review_budget),
            "native_training_threshold_flags": int(forest["baseline_flag"].sum()),
            "protocol": {
                "fit_rows": int(len(train)),
                "evaluation_rows": int(len(evaluation)),
                "training_only_features": list(("amount", "abs_amount", "category_zscore", "is_weekend", "day_of_month", "is_credit")),
                "model": "sklearn IsolationForest(n_estimators=200, contamination=0.05, random_state=42), fit on training-period features only",
                "score_orientation": "baseline_score = -decision_function(evaluation); larger means more anomalous because sklearn decision_function is larger for normal points",
                "native_flag": "predict(evaluation) using the model's training-fitted contamination threshold",
                "review_budget_selection": "For a requested review budget, rank only evaluation scores descending and review exact top-K=ceil(n_eval*budget); tie-break by stable source_row_id. This is operational ranking, not a threshold fitted to holdout labels or distributions.",
                "feature_fit": "Raw feature definitions follow the production-shaped feature set, but category mean/std used by category_zscore are fitted on training rows only and frozen for evaluation.",
                "difference_from_production": "Production detector fits Isolation Forest and batch feature statistics on the complete input dataset. The experiment intentionally fits model and feature statistics only on the designated training period. Production API/behavior is unchanged.",
            },
        },
        "threshold_sensitivity": {
            "budgets": list(REVIEW_BUDGETS),
            "fcas": {str(b): budget_report(fcas_scores, b) for b in REVIEW_BUDGETS},
            "statistical": {str(b): budget_report(stat["baseline_score"], b) for b in REVIEW_BUDGETS},
            "isolation_forest": {str(b): budget_report(forest["baseline_score"], b) for b in REVIEW_BUDGETS},
        },
        "weight_sensitivity": _sensitivity(train, evaluation, fcas_scores, identifiers),
        "limitations": [
            "UCI Online Retail has no verified fraud labels; no real-world fraud precision, recall, F1, AUC, or superiority conclusion is supported.",
            "The source contains line items rather than necessarily independent transactions; customer IDs are incomplete.",
            "Synthetic amount perturbations test only the specified transformations and are not representative of fraud.",
            "Experimental statistical and Isolation Forest baselines intentionally differ from production batch fitting; see each protocol record.",
        ],
    }
    result["synthetic_perturbation"] = _synthetic_experiment(train, evaluation, cfg, identifiers)

    top = evaluation.join(fcas).sort_values(["fcas_score", "source_row_id"], ascending=[False, True], kind="mergesort").head(25)
    columns = [c for c in [
        "source_row_id", "transaction_id", "transaction_date", "description", "quantity", "unit_price",
        "transaction_amount", "customer_id", "is_cancellation", "is_return", "fcas_score",
        "fcas_robust_amount", "fcas_peer", "fcas_velocity", "fcas_temporal", "fcas_reason",
    ] if c in top.columns]
    output_dir.mkdir(parents=True, exist_ok=True)
    top[columns].to_csv(output_dir / "representative_fcas_flagged.csv", index=False)
    result["execution"] = {
        "wall_seconds": float(time.perf_counter() - start),
        "max_rss_kb_process_peak": int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss) if resource else None,
    }
    (output_dir / "results.json").write_text(json.dumps(result, indent=2, default=str) + "\n")
    print(json.dumps(result, indent=2, default=str))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("output_dir", type=Path)
    args = parser.parse_args()
    run(args.source, args.output_dir)
