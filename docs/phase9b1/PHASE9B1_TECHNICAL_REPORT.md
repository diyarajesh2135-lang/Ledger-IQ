# Phase 9B.1 Technical Report — FCAS Experimental Validation and Corrections

## Executive summary

Phase 9B.1 is a targeted correction of the Phase 9B Financial Contextual Anomaly Score (FCAS) experiment, not a rebuild. The original FCAS configuration is retained as primary, the uploaded checkpoint and the historical Phase 9B results were preserved, and production anomaly-detection routes/API behavior were not changed.

The corrected real UCI experiment uses a chronological 60/40 split; all learned experimental baselines and feature statistics are fit on the earlier training period, then applied to the later holdout. The held-out FCAS stream starts with relevant final training-period velocity events. Synthetic perturbations retain originals and assign injected labels directly to separate copies. Weight alternatives are prespecified sensitivity probes, not holdout-tuned candidates.

FCAS remains an **unsupervised review-prioritization score**, not a fraud probability or a fraud label. UCI Online Retail has no verified fraud labels, so the report makes **no real-world fraud-detection or model-superiority claim**.

## Project structure

The checkpoint is a complete application repository, not a standalone FCAS package. Production FastAPI services are under `backend/app/`; research/evaluation code, dataset adapters, manifests, metrics, and FCAS are under `backend/experiments/`; Python regression tests are under `backend/tests/`; the Vite/React frontend is under `client/src/`; and historical phase documentation is under `docs/`. The experiment/production split made it possible to make the FCAS corrections without editing production detector code. The archive also retains earlier flat root-level copies and demo artifacts; Phase 9B.1 does not consolidate those unrelated historical files. See [PROJECT_STRUCTURE_ANALYSIS.md](PROJECT_STRUCTURE_ANALYSIS.md) for the directory map and structural findings.

## Corrected experiment protocol

### Data and split

The source was UCI Online Retail, normalized with the repository's existing adapter. The raw workbook and normalized CSV are excluded from the deliverable checkpoint; the measured normalized-input SHA-256 is recorded in `backend/experiments/results/uci_fcas_phase9b1/results.json`.

| Item | Measured value |
|---|---:|
| Source rows | 541,909 |
| Eligible rows | 541,909 |
| Excluded rows | 0 |
| Training period, first 60% | 325,145 |
| Chronological holdout, final 40% | 216,764 |
| Training start | 2010-12-01 08:26 |
| Training boundary | 2011-09-04 13:15 |
| Holdout start/end | 2011-09-04 13:15 / 2011-12-09 12:50 |
| Exclusion rule | Missing transaction date or transaction amount |

Rows are stably sorted by `transaction_date`, then `source_row_id`; the split is a row-based chronological split. Since the boundary timestamp occurs in both partitions, the stable source identifier defines deterministic order among equal-time rows.

### FCAS and causal velocity

The primary weights remain the Phase 9B configuration:

```text
FCAS = 0.40 × robust_amount
     + 0.30 × peer
     + 0.20 × velocity
     + 0.10 × temporal
```

All components are clipped to `[0, 1]`. Historical centers/scales and customer statistics are fit on training rows only. Before evaluation begins, each known customer's velocity deque is seeded with training-period events still in the one-hour trailing window at the training boundary. Evaluation rows are processed in timestamp order; each score is calculated before its current event is appended. `reset_stream()` restores a copy of the same training seed for each pass.

Out-of-order input is explicitly sorted by timestamp and a stable identifier (`source_row_id`, or `experiment_record_id` for synthetic copies); scores are returned aligned to the original unique DataFrame index. Equal timestamps use the stable ID and final caller row order as a deterministic tie-break. A missing customer ID yields no customer peer, velocity, or temporal evidence; the global robust amount component remains. A known sparse customer retains Phase 9B's global robust fallback, and its reason is identified as **global fallback peer deviation**, not customer-specific peer evidence.

The zero-MAD policy uses `max(0.01 × |median|, 1)` as denominator floor. Missing amounts yield zero robust evidence; extreme finite/infinite values saturate at the component cap. Negative amounts, returns, cancellations, and round values are treated as data values, not fraud rules. Reasons are tied to the actual component thresholds (score `>= 0.5`) and distinguish customer-specific peer evidence from the sparse-group fallback.

### Baselines

The production statistical rules and Isolation Forest implementation/API were not modified. Experimental comparators are train-fitted:

- **Statistical reference:** the production-shaped rules are applied using training-only median, mean, standard deviation, and category-feature statistics. This differs from the production detector, which calculates its rule thresholds/category features from each complete input batch. The experimental variant freezes train statistics to avoid using holdout distributions.
- **Isolation Forest:** `IsolationForest(n_estimators=200, contamination=0.05, random_state=42)` is fitted on the 325,145 training rows and scored on the 216,764 holdout rows. The six production-shaped features are `amount`, `abs_amount`, category z-score, weekend indicator, day of month, and credit/debit indicator. Category mean/std feature statistics are fitted on training data only and frozen for evaluation.
- **Score orientation:** the experiment stores `-decision_function(evaluation)`, because scikit-learn's decision function is larger for normal rows. Thus, larger experimental scores mean more anomalous.
- **Native flags versus review budget:** `predict(evaluation)` applies the model's training-fitted contamination threshold and flagged 10,178 holdout rows. Separately, review budgets rank evaluation scores descending and select exact top `K = ceil(n_evaluation × budget)`, with stable `source_row_id` tie-breaking. The review budget selects a queue size; it does not refit or calibrate the model on holdout labels/distributions. The 5% top-K contains 10,839 rows.

These experimental comparators are not numerically identical to production's batch-fitted behavior. Their protocol differences are recorded in the results JSON. Raw flag counts are not used to claim superiority.

## Measured real UCI results

### Primary FCAS

| Quantile / budget | Value |
|---|---:|
| Min | 0.0000 |
| 25th percentile | 0.0998 |
| Median | 0.2053 |
| 75th percentile | 0.3297 |
| 95th percentile | 0.6334 |
| 99th percentile | 0.8169 |
| Max | 0.9560 |
| 1% review volume | 2,168 rows (1.0002%) |
| 5% review volume | 10,839 rows (5.0004%) |
| 10% review volume | 21,677 rows (10.0003%) |

At the 5% budget, quarterly holdout review volumes were 2,290 / 45,786 (2011 Q3) and 8,549 / 170,978 (2011 Q4). Because a threshold alone can include ties, results preserve both the score threshold/tie count and the exact stable top-K selection count.

### Train-fitted comparators at 5%

| Method | Native rule/model flags on holdout | Exact top-K review queue | Notes |
|---|---:|---:|---|
| FCAS (primary) | Not a native fraud flag | 10,839 | Review rank only |
| Statistical rules | 313 | 10,839 | Score is 0 / 0.5; threshold tie count is all 216,764 rows at score 0, so threshold-based volume is not meaningful |
| Isolation Forest | 10,178 | 10,839 | Native threshold fit on train; review queue is separately selected from holdout score ranks |

The experimental Isolation Forest score distribution has median `-0.2115`, 95th percentile `-0.0061`, 99th percentile `0.1028`, and maximum `0.2044` after the explicitly documented orientation. None of these distributions establishes real fraud performance.

### Weight sensitivity and score stability

The alternatives were fixed before examining holdout sensitivity outputs. The original Phase 9B configuration remains primary; none of the alternatives is selected based on the reported holdout.

| Configuration | Weights (amount / peer / velocity / time) | Spearman vs primary | Top-1% overlap | Top-5% overlap | Top-10% overlap |
|---|---|---:|---:|---:|---:|
| Primary Phase 9B | 0.40 / 0.30 / 0.20 / 0.10 | 1.0000 | 100.0% | 100.0% | 100.0% |
| Amount-heavy | 0.55 / 0.20 / 0.15 / 0.10 | 0.9799 | 92.7% | 89.9% | 83.5% |
| Equal components | 0.25 / 0.25 / 0.25 / 0.25 | 0.9743 | 89.4% | 82.3% | 85.5% |
| Context-heavy | 0.30 / 0.35 / 0.25 / 0.10 | 0.9892 | 94.6% | 90.7% | 90.7% |

The exact review volumes are fixed by budget for every configuration: 2,168 at 1%, 10,839 at 5%, and 21,677 at 10%. Full top-K intersection counts, Jaccard overlap, score distributions, all budget thresholds, and per-variant scoring runtimes are in `results.json`. Across the three alternatives, rank correlation versus primary ranged from 0.9743 to 0.9892; top-5% overlap fraction ranged from 82.3% to 90.7%. This is sensitivity, not evidence that any configuration is more accurate.

### Synthetic perturbation (not real-world fraud performance)

A deterministic sample of 2,000 held-out originals was retained unchanged. One hundred additional copies were created; all 100 nonzero amounts were multiplied by 8, and none of the selected amounts were zero. The resulting synthetic set contains 2,100 unique experiment record IDs. Labels were assigned directly to injected copies, and records were chronologically sorted before FCAS scoring.

| Synthetic-only measure | Result |
|---|---:|
| Precision | 0.5143 |
| Recall | 0.5400 |
| PR-AUC | 0.3820 |
| Precision@K (K=105, 5%) | 0.5143 |
| Recall@K | 0.5400 |

These values measure only recovery of the specified artificial amount transformation. They are **not** real-world fraud-detection metrics, do not identify fraud, and do not support a claim that FCAS detects fraud.

## Runtime and reproducibility

The final UCI run took **157.98 seconds** wall time and reported **907,600 KB** process peak RSS. Platform/library versions, normalized input hash, train/evaluation dates, and all sensitivity/synthetic measurements are recorded in `backend/experiments/results/uci_fcas_phase9b1/results.json`.

Recreate the normalized source and rerun from the repository root (raw data is not included in the checkpoint):

```bash
mkdir -p /tmp/uci-online-retail/raw /tmp/uci-online-retail/normalized
curl -L --fail -o /tmp/uci-online-retail/raw/online_retail.zip \
  https://archive.ics.uci.edu/static/public/352/online+retail.zip
unzip -o /tmp/uci-online-retail/raw/online_retail.zip \
  -d /tmp/uci-online-retail/raw
PYTHONPATH=backend python -m experiments.scripts.prepare_uci_online_retail \
  "/tmp/uci-online-retail/raw/Online Retail.xlsx" \
  /tmp/uci-online-retail/normalized
PYTHONPATH=backend python -m experiments.fcas.run_experiment \
  /tmp/uci-online-retail/normalized/uci_online_retail_normalized.csv \
  backend/experiments/results/uci_fcas_phase9b1
```

The new results directory contains `results.json` and `representative_fcas_flagged.csv`. The original Phase 9B report and `backend/experiments/results/uci_fcas/` outputs are preserved separately.

## Regression validation

Executed with `PYTHONPATH=backend` in the extracted Phase 9B.1 working copy:

| Check | Result |
|---|---:|
| Python compilation (`compileall` on FCAS, experiment metrics, and FCAS tests) | Passed |
| FCAS-focused suite (`backend/tests/experiments/test_fcas.py`) | 19 passed |
| Phase 9A experiment/adapter/metrics plus production anomaly/classification regression subset | 40 passed |
| Full existing backend suite (`backend/tests`) after installing the checkpoint's declared test/runtime dependencies | 158 passed, 1 skipped, 5 dependency/deprecation warnings |
| Skipped test | Pretrained PaddleOCR integration is opt-in (`RUN_REAL_OCR_TESTS=1`); it was not run |

The earlier initial full-suite attempts stopped on missing environment dependencies; the final full-suite run passed against the final tie-order and test changes. The skipped pretrained OCR integration is opt-in (`RUN_REAL_OCR_TESTS=1`) and was not run. No result is described as passing unless actually executed.

## Limitations and unresolved issues

UCI Online Retail has no verified fraud outcomes, incomplete customer IDs, and line items that are not necessarily independent transactions. Equal-time ordering uses a technical stable identifier. The Isolation Forest and statistical reference intentionally use a train-only feature/statistic protocol that differs from production's complete-input batch behavior. Synthetic amount multiplication/zero replacement is narrow and arbitrary. Weight stability cannot substitute for labeled quality validation. Runtime and memory are host-dependent. FCAS is experimental and should not be promoted as a fraud detector or integrated into production on the basis of these measurements alone.
