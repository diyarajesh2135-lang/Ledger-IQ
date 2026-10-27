# Phase 9E.2 Results — CORD v2 Final Test Split

**Evaluation:** 100 real CORD v2 Indonesian receipts; final test split; 100 complete text references; the same local PaddleOCR model and documents were used in all arms. All arms completed with **0/100 failed documents**. The full method, source revision, label conversion, frozen settings, reproducibility hashes, protocol note, and limitations are in [`PHASE9E2_TECHNICAL_REPORT.md`](PHASE9E2_TECHNICAL_REPORT.md).

## Aggregate comparison

| Arm | CER | WER | Field exact match | Total exact match | Mean latency | p95 latency | Failure rate |
|---|---:|---:|---:|---:|---:|---:|---:|
| Production preprocessing + production extractor | 43.06% | 60.26% | 23/199 (11.56%) | 16/95 (16.84%) | 16.29 s | 38.80 s | 0.00% |
| Adaptive preprocessing + production extractor | 26.74% | 43.95% | 48/199 (24.12%) | 30/95 (31.58%) | 27.87 s | 96.33 s | 0.00% |
| Adaptive preprocessing + experimental ranker | 26.74% | 43.95% | 74/199 (37.19%) | 42/95 (44.21%) | 27.87 s | 96.33 s | 0.00% |

Field exact-match is candidate exact match across 199 available subtotal/tax/total labels. Candidate coverage was 25.63% baseline, 41.71% adaptive + production extractor, and 65.83% adaptive + ranker.

| Field | Labeled documents | Production baseline | Adaptive + production extractor | Adaptive + ranker |
|---|---:|---:|---:|---:|
| Invoice/receipt number | 0 | Unavailable | Unavailable | Unavailable |
| Date | 0 | Unavailable | Unavailable | Unavailable |
| Subtotal | 64 | 7/64 (10.94%) | 18/64 (28.13%) | 32/64 (50.00%) |
| Tax | 40 | 0/40 (0.00%) | 0/40 (0.00%) | 0/40 (0.00%) |
| Total | 95 | 16/95 (16.84%) | 30/95 (31.58%) | 42/95 (44.21%) |

## Paired adaptive-minus-baseline differences

Intervals are 4,000-resample paired-document percentile bootstrap 95% intervals. These are macro per-document deltas; they need not equal differences between micro aggregate rates.

| Arm | Metric | Mean delta | 95% CI | n |
|---|---|---:|---:|---:|
| Adaptive + production extractor | CER | −13.55 pp | [−20.74, −6.39] pp | 100 |
| Adaptive + production extractor | WER | −12.82 pp | [−21.74, −3.86] pp | 100 |
| Adaptive + production extractor | Field exact match | +13.72 pp | [+5.90, +21.35] pp | 96 |
| Adaptive + production extractor | Total exact match | +14.74 pp | [+4.21, +25.26] pp | 95 |
| Adaptive + production extractor | Latency | +11.58 s | [+8.18, +15.27] s | 100 |
| Adaptive + ranker | Field exact match | +26.74 pp | [+18.58, +34.38] pp | 96 |
| Adaptive + ranker | Total exact match | +27.37 pp | [+16.84, +37.89] pp | 95 |
| Adaptive + ranker | Latency | +11.58 s | [+8.31, +15.28] s | 100 |

The adaptive production-extractor arm reduced aggregate micro CER by 16.32 percentage points (37.9% relative) and WER by 16.31 points (27.1% relative), while mean latency rose by 11.58 seconds (71.0%). The ranker improved candidate field accuracy further but shared the adaptive arm's text metrics and similar latency.

## Quality-condition results

Quality tags overlap and are heuristic. Values are point estimates only; there are no subgroup confidence intervals. The prespecified minimum `n=5` was applied; the high-frequency-residual group had `n=3`, so its accuracy metrics were suppressed.

| Condition | n | CER baseline → adaptive | Field exact baseline → adaptive → ranker | Total exact baseline → adaptive → ranker |
|---|---:|---:|---:|---:|
| Blur indicator low | 9 | 50.97% → 25.49% | 5.88% → 11.76% → 29.41% | 0.00% → 11.11% → 22.22% |
| Clean by configured heuristics | 5 | 47.13% → 12.16% | 20.00% → 10.00% → 30.00% | 20.00% → 20.00% → 60.00% |
| Low contrast | 17 | 47.53% → 31.14% | 9.09% → 42.42% → 45.45% | 6.25% → 50.00% → 50.00% |
| Low resolution | 27 | 56.01% → 21.01% | 0.00% → 28.57% → 38.10% | 0.00% → 29.17% → 37.50% |
| Skew indicator detected | 34 | 45.84% → 26.79% | 19.05% → 26.98% → 39.68% | 25.81% → 35.48% → 45.16% |
| Uneven-illumination indicator high | 78 | 40.91% → 26.36% | 11.95% → 22.01% → 36.48% | 18.92% → 28.38% → 41.89% |

## Interpretation and protocol note

On this CORD test set, paired accuracy intervals favored the adaptive arms, but mean latency increased approximately 71%. This is a dataset-specific accuracy/latency trade-off, not evidence of general production superiority. The set is curated, Indonesian-only, and has no number/date labels; the application's English OCR model was not adapted to Indonesian. None of the arms extracted an annotated tax amount exactly (0/40).

A preregistration deviation occurred: a preliminary final-split process reached 4/100 before the required importer step and was terminated without result artifacts; a subsequent timing-only diagnostic processed one test page. The preregistered “run final split once” instruction was therefore not literally met. No accuracy metrics, transcripts, or reference values from those operations were used, and no pipeline settings were changed. Treat this as **exploratory real-data validation** and use a fresh holdout for confirmatory claims.

The anonymized per-document comparisons and complete machine-readable summary are maintained outside the checkpoint in `phase9e1_results_report.md` and `phase9e1_benchmark.json`. They omit receipt images, raw OCR/reference text, field values, original IDs, and source paths.
