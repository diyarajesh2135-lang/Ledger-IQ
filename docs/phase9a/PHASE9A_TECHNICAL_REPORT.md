# Phase 9A technical report

## Scope

Phase 9A adds an isolated experimental data and evaluation layer. Production upload, preprocessing, analysis, OCR, RAG, authentication, security, reporting, and frontend behavior are unchanged. No new anomaly, fraud, or OCR algorithm was implemented.

## Dataset status

- **UCI Online Retail:** acquired from UCI and inspected. Verified source shape is **541,909 rows × 8 columns**. Observed values include 1,454 missing descriptions, 135,080 missing customer IDs, 5,268 duplicate rows, 9,288 cancellation-prefixed invoice rows, 10,624 negative-quantity rows, two negative-unit-price rows, and 2,515 zero-unit-price rows. Dates span 2010-12-01 08:26 through 2011-12-09 12:50. These are source observations, not benchmark results.
- **IEEE-CIS Fraud Detection:** not downloaded. The adapter was tested using small schema fixtures only. No fraud metric or row count is claimed.
- **SROIE:** not downloaded. The benchmark manifest and OCR metric functions are present; no OCR metric or dataset result is claimed.

## Canonical data layer

`backend/experiments` separates source data, normalized records, experiment features, labels, predictions, and metrics. The UCI adapter preserves returns, cancellations, negative prices, missing identifiers, descriptions, and duplicates. The IEEE adapter preserves `isFraud` and `TransactionID`, joins identity features only by `TransactionID`, and rejects train/test overlap. Manifests record source, access, transformations, quality observations, split policy, metrics, and limitations.

## Baselines

The existing production Isolation Forest/statistical anomaly service is registered as a future UCI baseline, but no claim is made that a complete baseline experiment has run. UCI has no verified fraud label, so it must not be used to report fraud accuracy. The existing PaddleOCR service is registered as a future SROIE baseline, but no SROIE inference was run. A future IEEE baseline must fit preprocessing on training data only and report imbalance-aware classification metrics.

## Reproduction

```bash
cd <Phase 9A project root>
PYTHONPATH=backend pytest -q backend/tests/experiments
PYTHONPATH=backend python -m experiments.scripts.prepare_uci_online_retail \
  backend/data/experiments/raw/uci_online_retail/'Online Retail.xlsx' \
  backend/data/experiments/normalized/uci_online_retail
```

Raw datasets and generated experiment outputs are local working data and are excluded from the Phase 9A source checkpoint. Fixed seed `42` is used for configurations where a stochastic experiment is later executed.

## Recommended next phase

Proceed to Phase 9B only after this checkpoint is accepted. Phase 9B may implement and evaluate the new anomaly/fraud algorithm against the adapters and documented splits. A separate OCR phase may implement the proposed OCR algorithm after SROIE access and terms are confirmed.
