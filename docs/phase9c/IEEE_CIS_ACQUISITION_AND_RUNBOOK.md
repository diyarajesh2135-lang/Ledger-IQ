# Phase 9C IEEE-CIS Acquisition and Runbook

## Access and file requirements

IEEE-CIS Fraud Detection is a Kaggle competition dataset. In this workspace, no Kaggle connector, Kaggle API credentials, or competition CSV files were available. Therefore, no real IEEE-CIS rows were read, joined, trained on, or scored. No access restriction was bypassed. Fixture tests validate code behavior only; they are **not** model-performance results.

To run the real experiment:

1. Open the official [IEEE-CIS Fraud Detection competition](https://www.kaggle.com/competitions/ieee-fraud-detection) using an account with access.
2. Review and accept the currently applicable competition rules/access terms yourself.
3. Download the labeled `train_transaction.csv` and the associated `train_identity.csv` using the authorized Kaggle download flow (Kaggle UI or the official Kaggle CLI). Do not share Kaggle credentials with the project, commit a token, or use mirrors that circumvent competition access.
4. Keep the downloaded files in a private local directory outside the repository. The script will not download data automatically.

The following unlabeled competition test files are deliberately **not** used for evaluation: `test_transaction.csv`, `test_identity.csv`, and `sample_submission.csv`. The experiment makes no Kaggle leaderboard submission or claim.

## Reproducible command

From the Phase 9C repository root, with the project's Python dependencies installed:

```bash
PYTHONPATH=backend python -m experiments.fraud_supervised.run_ieee_cis \
  --data-dir /private/path/to/ieee-cis \
  --output-dir backend/experiments/results/ieee_cis_phase9c
```

`--data-dir` must contain exactly the required inputs:

```text
train_transaction.csv
train_identity.csv
```

If either input is absent, the command exits with a clear error. It does not silently substitute fixture data. On a real run, outputs include:

- `results.json` — source hashes, input audit, split and class counts, configurations, validation-frozen thresholds, held-out metrics, and runtimes.
- `manifest.json` — experiment/data provenance and feature/split details.
- `test_predictions_logistic_regression.csv`
- `test_predictions_hist_gradient_boosting.csv`

Prediction files contain the internal chronological test identifiers, true labels for evaluation, predicted probability, frozen decision threshold, and review-candidate flag. Treat these outputs as private financial data; do not upload them or expose individual records.

## Data audit and join

The runner reads the two original tables separately and records row/column schemas, missing values, full-row and key duplicate counts, target counts, and key overlap before joining. It rejects missing/duplicate transaction identifiers, a missing/nonbinary `isFraud` target, duplicate identity identifiers, invalid `TransactionDT`, or `isFraud` in the identity table. Only after the audit does it call the existing Phase 9A IEEE-CIS adapter to perform a **left one-to-one join on `TransactionID`**. The transaction row count must remain unchanged. Transactions with no identity row are retained with missing identity features, and join coverage/unmatched counts are recorded. This design must be reconsidered if future source inspection shows different key semantics; it does not infer join cardinality from the fixtures.

## Splitting and leakage boundary

The labeled transaction file is divided chronologically into requested 70% train / 15% validation / 15% test partitions using `TransactionDT`, split only between whole equal-time groups. Actual row fractions may differ slightly to avoid breaking a group with the same time value. `TransactionDT` is a competition-relative time offset, **not a calendar date**. No calendar timestamp is invented. `TransactionID` provides deterministic ordering among equal-time rows and is excluded from the feature matrix. The unlabeled competition test set is not used to claim performance.

Features are selected from numeric columns in the training partition only. `isFraud` and `TransactionID` are always excluded; nonnumeric source fields are recorded as excluded. Imputation, missingness-indicator construction, and standardization are inside each scikit-learn pipeline and fit on the training partition only. No resampling is used. Both models use `class_weight="balanced"` learned from training labels. Identity attributes that remain numeric can still encode entity-level associations; see the report's limitations.

Each model's operating cutoff is selected from its validation probabilities using a prespecified **1% review budget** (stable identifier tie-break), then frozen before the test labels are evaluated. Test metrics include every score at or above that frozen scalar cutoff; if probabilities tie at the cutoff, the realized test review volume can exceed 1%, and the result reports the tie count and actual volume. The cutoff does not use test labels.

## Reproducibility and outputs

Random state is 42. Model configuration, source-file SHA-256 hashes, missingness/duplicate/key-coverage audit, class counts, split boundaries, feature names, thresholds, evaluation metrics, and training/inference times are written to output manifests. The runner does not persist fitted models or modify production services. No production anomaly detector, FCAS, risk score, or frontend workflow is changed by Phase 9C.
