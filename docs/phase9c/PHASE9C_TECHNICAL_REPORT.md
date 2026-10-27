# Phase 9C Technical Report — Supervised IEEE-CIS Fraud Experiment

## Executive summary

Phase 9C adds a **separate supervised fraud experiment** beside the existing unsupervised FCAS anomaly ranker. FCAS is not relabeled or treated as a fraud probability. The new work lives only under `backend/experiments/fraud_supervised/`, a Phase 9C manifest, and new tests/documentation. It does not replace production anomaly detection, FCAS, the risk engine, or the frontend.

### Real-data status: not executed

The requested source is the Kaggle [IEEE-CIS Fraud Detection competition](https://www.kaggle.com/competitions/ieee-fraud-detection). The current workspace had **no local `train_transaction.csv` / `train_identity.csv`, no Kaggle connector, and no Kaggle credentials**. Consequently, no original IEEE-CIS table was available for inspection, no real-data join or model fit occurred, and no real dataset counts, model measurements, probabilities, or performance metrics are reported. Kaggle access rules were not bypassed. The experiment was implemented and tested with small, deterministic **schema fixtures used only by unit tests**. Those test fixtures are not an experimental dataset and provide no evidence of fraud-detection quality.

To run later, obtain the two labeled training files through an authorized Kaggle account after accepting the applicable competition terms; follow [IEEE_CIS_ACQUISITION_AND_RUNBOOK.md](IEEE_CIS_ACQUISITION_AND_RUNBOOK.md). The script fails clearly when the files are missing and never downloads a substitute dataset.

## What is implemented

### Data inspection and safe join

`pipeline.inspect_raw_tables()` records the transaction and identity tables separately before merge: schema names, row/column counts, full-row duplicates, key duplicates/nulls, missing-value counts, target distribution/prevalence, TransactionDT range, ID intersection, and unmatched-key counts. `prepare_labeled_frame()` then checks the required source schema, rejects missing/duplicate `TransactionID`, missing/nonbinary `isFraud`, invalid `TransactionDT`, a target column in identity data, and target/outcome-like columns outside the designated target. It uses the existing Phase 9A adapter's **left one-to-one join on `TransactionID`** and asserts transaction row count/ID uniqueness remain unchanged. Unmatched transaction rows remain in the data with missing identity fields.

This is a guarded join policy, not a claim that the source tables were inspected in this workspace: without the real files, the pipeline's inspection/validation must run first on authorized copies. Identity key cardinality is explicitly checked; duplicate keys are rejected rather than silently multiplying rows.

### Split, features, and preprocessing

The labeled transaction data is divided into requested 70% train / 15% validation / 15% test by ascending `TransactionDT`, with cut points only between whole equal-time groups. Actual row fractions may vary slightly to preserve time groups. `TransactionDT` is treated as a competition-relative numeric offset, not converted to a calendar timestamp. `TransactionID` is a deterministic tie-break only and is never a feature. Partitions are disjoint by transaction ID and non-overlapping by relative time.

Numeric feature selection is performed from the training partition. `isFraud` and `TransactionID` are forbidden features; nonnumeric columns are reported as excluded. Each estimator pipeline fits median imputation, missingness indicators, and standardization using training rows only. No sampling/resampling is used. Both models use balanced class weights. The labeled input is the competition's training set; the unlabeled `test_transaction.csv` is not used as an evaluation set.

### Models and threshold policy

1. **Logistic Regression** — interpretable linear baseline; `C=1.0`, `solver=liblinear`, `max_iter=300`, `class_weight=balanced`, seed 42. Standardized coefficients are reported as associations, not causes.
2. **HistGradientBoostingClassifier** — nonlinear comparator; learning rate 0.08, 120 iterations, at most 31 leaves, minimum leaf size 30, L2=1, balanced class weights, early stopping, seed 42.

Both models are trained on the same training rows, validated on the same validation rows, and compared on the same chronological test rows. A 1% review budget is fixed in the configuration. Each model's validation probabilities determine its cutoff (descending probability, stable `TransactionID` tie-break); the cutoff is frozen before test evaluation. Test flags include all predictions at or above the frozen cutoff, so ties can make the realized test queue exceed 1%; actual volume/ties are measured and reported.

### Evaluation and explainability

The real-data runner computes precision, recall, F1, macro F1, confusion matrix, average-precision PR-AUC, supplementary ROC-AUC, precision/recall at the frozen review threshold, Brier score, probability calibration bins, class counts/prevalence, thresholded queue volume, training time, validation inference time, and test inference time. Accuracy is not used as the primary success metric. Metrics are not emitted for an incomplete run.

Logistic coefficients are reported for the fitted standardized linear model only. The tree model does not receive fabricated explanations; no unsupported local explanation is claimed. A high score is a **review candidate**, not a fraud determination and never an automatic transaction block.

## Fixture-test results (software checks only)

The new suite has **11 passing fixture-only tests**. Coverage is summarized below.

| Area | Covered checks |
|---|---|
| Data contract | Binary target validation; separate source-table audit; one-to-one join; unmatched IDs; duplicate/null keys |
| Splitting/features | Chronological three-way integrity; disjoint IDs; whole equal-time groups; relative-time handling; label/TransactionID exclusion |
| Preprocessing | Train-only imputation/scaling; validation values cannot alter fitted statistics; missing-value handling |
| Imbalance/threshold | Class counts; balanced weights; validation-only 1% review cutoff; numeric ID tie handling and tie-volume reporting |
| Metrics | Hand-checked precision/recall/F1/macro-F1, confusion matrix, PR-AUC, ROC-AUC and Brier score |
| Reproducibility/output | Both model predictions repeat at the configured seed; common test rows and inference output schema |

These checks validate implementation contracts on small in-memory fixtures. **They are not model training/evaluation results and must not be presented as measured IEEE-CIS performance.** Current manifest state is `real_data_unavailable_pipeline_fixture_tests_only`; `measured_results` is `null` by design.

`compileall` passed. The new Phase 9C suite passed **11/11**; the combined experiment, adapter/metrics, Phase 9B.1 FCAS, production anomaly, and classification regression subset passed **51/51**. A CLI check with a deliberately absent local data directory exited with the expected missing-file error and made no download attempt. The full backend suite was not rerun for this phase; this phase adds only isolated experimental code/tests, and the relevant regression subset was run.

## Reproduction

Run from the repository root after authorized local file acquisition:

```bash
PYTHONPATH=backend python -m experiments.fraud_supervised.run_ieee_cis \
  --data-dir /private/path/to/ieee-cis \
  --output-dir backend/experiments/results/ieee_cis_phase9c
```

The runner writes `manifest.json`, `results.json`, and one test prediction CSV per model. It records source hashes and the full inspection/split/model settings. See the runbook for the exact filenames, split, cutoff, and data-handling instructions.

## Limitations and known risks

Real IEEE-CIS data was unavailable, so the checkpoint contains **no real-data counts or measured performance results**. Access remains governed by Kaggle, and only authorized files may be used. The planned internal chronological holdout is not a leaderboard score; `TransactionDT` is relative competition time rather than a calendar timestamp, and time grouping/drift must be checked against the acquired source. Fraud prevalence can differ across the 70/15/15 partitions and must be reported before interpreting future model results.

Balanced class weights and the 1% review budget are starting policies, not validated operational choices. Weighted-model probabilities may be poorly calibrated, so Brier score/calibration bins need review before any operational use. Numeric card/device/identity fields may encode entity associations, privacy risk, or temporal drift; coefficients are not causal, and the model may generalize poorly to future or novel entities. After obtaining real data, source-specific leakage, near-duplicates, and feature semantics still require review. Predictions remain **review candidates only**—never automatic fraud labels or blocks. This phase changes no production, FCAS, risk-engine, frontend, or OCR behavior.
