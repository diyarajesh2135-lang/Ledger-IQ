# Phase 9B technical report — Financial Contextual Anomaly Score

## Scope and preservation

Phase 9B was implemented in `<Phase 9B project root>`, a copy of the validated Phase 9A workspace. The Phase 8 production project and Phase 9A checkpoint were not overwritten. FCAS is confined to `backend/experiments/fcas`. Production anomaly-detection code, API contracts, frontend behavior, OCR, RAG, and security code were not changed.

FCAS is an **unsupervised review-prioritization score**. It is not a fraud probability and it does not label transactions as fraud.

## Algorithm

For each eligible transaction, FCAS computes four transparent components from `[0, 1]` values:

```text
FCAS = 0.40 × robust_amount
     + 0.30 × peer_deviation
     + 0.20 × velocity_deviation
     + 0.10 × temporal_deviation
```

The full equations and missing-data policy are in [FCAS_ALGORITHM_SPECIFICATION.md](FCAS_ALGORITHM_SPECIFICATION.md).

The amount component uses the historical median and median absolute deviation. The peer component uses customer-level historical statistics when a customer has at least five observations and otherwise falls back to the global amount component. Velocity counts earlier same-customer events within one hour. It is calculated before adding the current event to the stream. The temporal component uses circular hour-of-day distance from the customer’s historical median hour.

Negative amounts, negative quantities, returns, cancellations, missing descriptions, and missing customer IDs are retained. None is automatically suspicious. Missing customer IDs do not contribute peer, velocity, or temporal evidence.

Weights were fixed before evaluation. No weights or thresholds were tuned against the holdout. Review selection uses deterministic stable sorting and selects exactly the requested top-K records, which avoids falsely flagging every record when a baseline has tied zero scores.

## Real UCI experiment

The real UCI Online Retail normalized file was used. All 541,909 rows had valid transaction dates and derived amounts, so none were excluded by the experiment eligibility rule.

| Split | Rows |
|---|---:|
| Historical training period | 325,145 |
| Chronological evaluation period | 216,764 |
| Evaluation start | 2011-09-04 13:15 |
| Evaluation end | 2011-12-09 12:50 |
| Evaluation periods | 2011 Q3 and 2011 Q4 |

Historical statistics were fit on the first 60% of chronologically sorted records. Evaluation rows were scored in chronological order. Future evaluation rows were not used in features for earlier rows.

### FCAS results

At the fixed 5% review budget, FCAS selected 10,839 of 216,764 evaluation rows, or **5.0004%**. The score distribution was:

| Quantile | FCAS score |
|---|---:|
| Minimum | 0.0000 |
| 25th percentile | 0.1275 |
| Median | 0.2083 |
| 75th percentile | 0.3308 |
| 95th percentile | 0.6761 |
| 99th percentile | 0.8167 |
| Maximum | 0.9560 |

Review-budget stability was:

- **2011 Q3:** 45,786 rows; 2,290 selected; threshold 0.6988.
- **2011 Q4:** 170,978 rows; 8,549 selected; threshold 0.6713.

At the 1%, 5%, and 10% budgets, FCAS selected exactly 2,168, 10,839, and 21,677 records respectively. The full measured output is in `backend/experiments/results/uci_fcas/results.json`.

## Baselines

The existing production statistical rules and Isolation Forest feature/model configuration were reused through experimental wrappers. Production files were unchanged.

At the 5% review budget:

- **Statistical reference:** 109 records triggered the production statistical rules on the held-out slice. Its raw score distribution was almost entirely zero, with a maximum of 0.5. A threshold-based budget is therefore not meaningful without a tie-break rule; when deterministic top-K selection is applied, 10,839 records are selected but most are tied at zero. This is reported as a baseline limitation, not as a statistical performance result.
- **Isolation Forest reference:** 10,839 records were selected at the 5% review budget. Its 95th-percentile score was 0.5220. The production model flagged 10,839 records on the held-out slice with its native contamination configuration.

Because UCI Online Retail contains no verified fraud label, no fraud precision, recall, F1, accuracy, ROC-AUC, or fraud-detection superiority claim is made. FCAS is **not claimed to outperform Isolation Forest** based on these observations.

## Controlled synthetic perturbation

A separate controlled experiment sampled 2,000 held-out records using seed 42. One hundred copied records had their amounts multiplied by eight; zero amounts were replaced with 1,000. The original UCI records were not modified, and the injected indicator was known only for this synthetic test.

FCAS results against those synthetic injection labels were:

- Precision: **0.4950**
- Recall: **0.5000**
- PR-AUC: **0.4495**
- Precision@K at the 5% review budget: **0.4900**
- Recall@K: **0.4900**

These are synthetic perturbation results only. They are not real-world fraud-detection performance and do not demonstrate that FCAS detects fraud.

## Representative flagged records

The top 25 held-out records by FCAS score, including source identifiers, transaction values, cancellation/return indicators, component scores, and human-readable reasons, are stored in:

`backend/experiments/results/uci_fcas/representative_fcas_flagged.csv`

The output is descriptive evidence for review and is not a fraud label file.

## Runtime and reproducibility

- Wall-clock runtime: **49.05 seconds**
- Peak resident memory reported by the process: **713,476 KB**
- Python: recorded in `results.json`
- Platform: recorded in `results.json`
- Fixed seed: **42**

Re-run with:

```bash
cd <Phase 9B project root>
PYTHONPATH=backend python -m experiments.fcas.run_experiment \
  backend/data/experiments/normalized/uci_online_retail/uci_online_retail_normalized.csv \
  backend/experiments/results/uci_fcas
```

Raw datasets and generated normalized source data are excluded from the checkpoint archive. The normalized UCI file can be recreated using the Phase 9A acquisition guide and UCI source terms.

## Tests

- FCAS-focused tests: **8 passed**.
- Complete backend suite including Phase 9A tests: **147 passed, 1 skipped**.
- Existing warnings: 5 dependency/deprecation warnings from Starlette, FAISS/NumPy, and SHAP. No test failures occurred.

The focused tests cover robust deviation, zero MAD, sparse groups, missing customer IDs, negative returns, cancellations, causal velocity, determinism, score normalization, thresholding, baseline execution, and synthetic perturbation metrics.

## Limitations and next decision

UCI Online Retail is line-item retail data without verified fraud labels. Customer IDs are incomplete, and a line item is not necessarily an independent transaction. FCAS’s velocity baseline is intentionally simple. The statistical baseline has a large score tie at zero, making ordinary threshold comparisons unsuitable without deterministic top-K tie handling. The holdout covers two quarters, not all possible seasonal conditions.

Phase 9B is complete as an experimental algorithm and evaluation phase. No production integration is recommended yet because the available dataset does not support a real fraud-performance claim and the synthetic test results are only moderate.

## References

[1]: https://archive.ics.uci.edu/dataset/352/online+retail "UCI Online Retail dataset"
[2]: https://archive.ics.uci.edu/static/public/352/online+retail.zip "UCI Online Retail source download"
