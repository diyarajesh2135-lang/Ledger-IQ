# Phase 9E.2 Technical Report — CORD v2 Real-Receipt OCR Evaluation

**Status: completed.** The inherited Phase 9E.1 benchmark runner evaluated all 100 documents in the pinned CORD v2 test split. All three arms completed all 100 receipts with zero failed arms. This is a real, annotated receipt evaluation, separate from the earlier synthetic Phase 9D benchmark and fixture-only tests.

## Executive summary

On this 100-receipt Indonesian CORD v2 test set, the Phase 9D adaptive-preprocessing arm improved aggregate text and field accuracy versus the existing production-preprocessing baseline, while increasing mean processing latency by approximately 71%. The primary adaptive-versus-baseline paired 95% bootstrap intervals were favorable for CER, WER, overall field exact match, and total extraction exact match. The intervals for latency also show a clear increase. Therefore, the evidence supports an **accuracy/latency trade-off on this specific CORD test set**, not an unqualified claim that the adaptive pipeline is generally superior or production-ready.

The experimental field ranker, evaluated as a secondary arm on the same adaptive OCR output, improved candidate field exact-match accuracy further. It did not improve CER/WER because it shares the same adaptive OCR output. None of the arms recovered a correct tax value on the 40 documents with an annotated tax label. CORD does not annotate invoice/receipt number or date, so those field accuracies are unavailable.

## Source and dataset

The dataset is `naver-clova-ix/cord-v2`, revision `7f0115a4b758a71d6473b8d085751692da2fef98`, published under CC BY 4.0. It is public and ungated. Training shards were not downloaded or used. Source/access terms, attribution, exact Parquet checksums, and conversion details are in [`CORD_V2_SOURCE_AND_LICENSE.md`](CORD_V2_SOURCE_AND_LICENSE.md).

| Split | Role | Documents | Complete reference text | Subtotal labels | Tax labels | Total labels | Width range | Height range |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Validation | Import/workflow validation only; not used for tuning | 100 | 100 | 66 | 46 | 98 | 418–2,376 px | 648–4,224 px |
| Test | Final paired evaluation | 100 | 100 | 64 | 40 | 95 | 228–3,024 px | 336–4,096 px |

All 100 test documents are receipts. The test split has 2,356 annotated word tokens; the validation split has 2,186. Invoice/receipt number and date have **zero source annotations** in both splits. Blank or unsupported labels were left unavailable and excluded only from the corresponding field denominator.

The converter maps CORD `valid_line` word boxes to a deterministic text reference in geometric reading order, and maps annotated subtotal, tax, and total fields. Because this source is Indonesian, the conversion accepts only documented, unambiguous Rupiah formats (optional leading `Rp`, exact three-digit period grouping, and one/two-digit decimal commas). Ambiguous/unsupported money values stay blank. Images were copied from source PNG bytes unchanged. The metadata-only dataset manifest is `backend/experiments/manifests/cord_v2_phase9e2_manifest.json`; it contains no receipt text, monetary values, document IDs, or local paths.

## Frozen protocol and matched arms

The locked preregistration is `backend/experiments/manifests/phase9e2_preregistration.json`; full procedures are in [`PHASE9E2_PROTOCOL.md`](PHASE9E2_PROTOCOL.md). The inherited frozen Phase 9E.1 configuration is `backend/experiments/ocr_phase9e1/frozen_config.json`, protocol `phase9e1-frozen-v1`, SHA-256 `7ad34ea47fb03bf25086a895fff14a0ca45a9badc31921b9844170850b069ca3`. The CORD converter SHA-256 is `d18e9a0dddb4bac493126077ef86f175f91ee3a2c9c57c742950c2a55ba1cbe0`. No OCR, preprocessing, extraction, review-gate, or threshold overrides were used.

| Arm | Preprocessing and extraction |
|---|---|
| Baseline | Existing production `preprocess_document` + production `extract_invoice` |
| Adaptive (primary) | Phase 9D `adaptive_preprocess_document` + the same production `extract_invoice` |
| Adaptive + ranker (secondary) | Same adaptive images/OCR output + Phase 9D experimental field ranker |

The primary comparison holds extraction fixed to isolate preprocessing. All arms use the same local `InvoiceOCRService`, pretrained PaddleOCR English model, input documents, and document order. The model was not trained or fine-tuned. Warm-up used the inherited synthetic fixture only and is excluded from document latency. The final split was not used for tuning; the validation split was not used to tune either.

Frozen adaptive settings: maximum dimension 3,000 px; maximum upscale 1.65×; target short side 900 px; CLAHE clip limit 1.6 with grid 8; denoise `h=4`; unsharp amount 0.45 and sigma 1.0; adaptive threshold enabled with block size 31 and `C=9`; perspective correction disabled. Quality thresholds: analysis grid 4; low-resolution short side <600 px; blur Laplacian variance <45; low-contrast standard deviation <28 (severe <18); uneven-illumination standard deviation ≥18; high-noise MAD ≥3; skew confidence ≥0.36 and deskew angle 1°–8° (Hough limit 15° and minimum line fraction 0.07). PDF DPI was 200; the public CORD inputs were PNGs. Field-ranker settings were minimum score 0.60, winner margin 0.08, OCR confidence 0.35, arithmetic tolerance 0.02, and total relative tolerance 0.00001.

## Aggregate results

CER/WER are micro error rates; field exact match is candidate exact-match across the 199 annotated field instances; total exact match is exactness on the 95 annotated totals. Candidate coverage is the share of labeled fields for which a non-empty candidate was produced. A missing reference annotation is not treated as an error or filled in.

| Arm | CER | WER | Field exact / coverage | Total exact | Mean latency | p95 latency | Failed documents |
|---|---:|---:|---:|---:|---:|---:|---:|
| Production baseline | 43.06% | 60.26% | 23/199 (11.56%) / 51/199 (25.63%) | 16/95 (16.84%) | 16.29 s | 38.80 s | 0/100 |
| Adaptive + production extractor | 26.74% | 43.95% | 48/199 (24.12%) / 83/199 (41.71%) | 30/95 (31.58%) | 27.87 s | 96.33 s | 0/100 |
| Adaptive + experimental ranker | 26.74% | 43.95% | 74/199 (37.19%) / 131/199 (65.83%) | 42/95 (44.21%) | 27.87 s | 96.33 s | 0/100 |

Per-field exact-match results:

| Field | Available references | Production baseline | Adaptive + production extractor | Adaptive + experimental ranker |
|---|---:|---:|---:|---:|
| Invoice/receipt number | 0 | Unavailable | Unavailable | Unavailable |
| Date | 0 | Unavailable | Unavailable | Unavailable |
| Subtotal | 64 | 7/64 (10.94%) | 18/64 (28.13%) | 32/64 (50.00%) |
| Tax | 40 | 0/40 (0.00%) | 0/40 (0.00%) | 0/40 (0.00%) |
| Total | 95 | 16/95 (16.84%) | 30/95 (31.58%) | 42/95 (44.21%) |

The ranker emitted a non-empty tax candidate for 1/40 records but it was not exact; the other arms emitted no tax candidates. This distinction is why the tax exact-match result is 0/40 for every arm.

## Paired differences and uncertainty

Paired deltas below are candidate minus baseline, computed as macro per-document differences. Intervals are 4,000-resample paired-document percentile bootstrap 95% intervals. Negative CER/WER is favorable; positive exact-match accuracy is favorable; positive latency is slower. The micro aggregate differences in the previous table need not equal the mean macro paired deltas below.

| Candidate | Metric | Mean paired delta | 95% interval | Paired n |
|---|---|---:|---:|---:|
| Adaptive + production extractor | CER | −13.55 pp | [−20.74, −6.39] pp | 100 |
| Adaptive + production extractor | WER | −12.82 pp | [−21.74, −3.86] pp | 100 |
| Adaptive + production extractor | Field exact match | +13.72 pp | [+5.90, +21.35] pp | 96 |
| Adaptive + production extractor | Total exact match | +14.74 pp | [+4.21, +25.26] pp | 95 |
| Adaptive + production extractor | Mean latency | +11.58 s | [+8.18, +15.27] s | 100 |
| Adaptive + production extractor | Failure rate | 0.00 pp | [0.00, 0.00] pp | 100 |
| Adaptive + experimental ranker | CER | −13.55 pp | [−20.76, −6.44] pp | 100 |
| Adaptive + experimental ranker | WER | −12.82 pp | [−21.67, −3.69] pp | 100 |
| Adaptive + experimental ranker | Field exact match | +26.74 pp | [+18.58, +34.38] pp | 96 |
| Adaptive + experimental ranker | Total exact match | +27.37 pp | [+16.84, +37.89] pp | 95 |
| Adaptive + experimental ranker | Mean latency | +11.58 s | [+8.31, +15.28] s | 100 |
| Adaptive + experimental ranker | Failure rate | 0.00 pp | [0.00, 0.00] pp | 100 |

At the micro-aggregate level, primary adaptive CER fell by 16.32 percentage points (37.9% relative reduction), WER fell by 16.31 points (27.1% relative reduction), field exact match rose by 12.56 points, and total exact match rose by 14.74 points. Mean latency rose by 11.58 seconds (71.0%). These are results on this test set only.

## Image-quality subgroups

Subgroup tags are heuristic, overlapping conditions derived from the original pages using the frozen thresholds. Point estimates only are shown; there are no subgroup confidence intervals. The prespecified minimum `n=5` is enforced; the high-frequency-residual group (`n=3`) is suppressed. Because tags overlap, rows do not sum to 100 and are not independent samples.

| Condition | n | CER baseline → adaptive | Field exact baseline → adaptive → ranker | Total exact baseline → adaptive → ranker |
|---|---:|---:|---:|---:|
| Blur indicator low | 9 | 50.97% → 25.49% | 5.88% → 11.76% → 29.41% | 0.00% → 11.11% → 22.22% |
| Clean by configured heuristics | 5 | 47.13% → 12.16% | 20.00% → 10.00% → 30.00% | 20.00% → 20.00% → 60.00% |
| High-frequency residual high | 3 | Suppressed below minimum `n` | Suppressed | Suppressed |
| Low contrast | 17 | 47.53% → 31.14% | 9.09% → 42.42% → 45.45% | 6.25% → 50.00% → 50.00% |
| Low resolution | 27 | 56.01% → 21.01% | 0.00% → 28.57% → 38.10% | 0.00% → 29.17% → 37.50% |
| Skew indicator detected | 34 | 45.84% → 26.79% | 19.05% → 26.98% → 39.68% | 25.81% → 35.48% → 45.16% |
| Uneven-illumination indicator high | 78 | 40.91% → 26.36% | 11.95% → 22.01% → 36.48% | 18.92% → 28.38% → 41.89% |

All 100 documents are receipts, so there is no cross-type comparison in this dataset.

## Runtime, validation, and execution audit

The definitive run completed from 2026-10-14 16:44:24 UTC to 17:58:49 UTC (74 minutes 25 seconds). It used the six-logical-CPU, CPU-only sandbox; Python 3.12.3, PaddleOCR 3.7.0, PaddlePaddle 3.3.1, NumPy 2.2.1, and OpenCV 4.10.0. Paddle reported no CUDA support. Runtime thread settings were `OMP_NUM_THREADS=1` and `PADDLE_PDX_CPU_NUM_THREADS` unset (PaddleX default). The cached recognizer warm-up took 24.33 seconds and was excluded from document latency. Peak process RSS, including warm-up, was 9.75 GB. The Paddle runtime emitted one automatic max-side resizing warning for a 2,304×4,096 page; the document completed and no arm failed.

Both development and final splits passed the inherited Phase 9E.1 validator. The final-split importer accepted 100/100 real receipts with no errors or warnings and wrote a private integrity manifest outside the project/data tree. The final benchmark wrote 100 per-document comparisons, with zero failed arms. The Phase 9E.2 plus inherited Phase 9D/9E.1 OCR and invoice API/service regression subset reported **62 passed, 1 skipped**, one third-party deprecation warning. Syntax and all three CLI help checks passed.

**Protocol deviation:** Before the required validator→importer→final-run sequence was completed, a preliminary final-split process reached 4/100 and was terminated; it wrote no result artifacts. A later timing-only diagnostic processed one test page and emitted stage durations and OCR-character counts, but no transcript, reference text, prediction values, or accuracy score. Therefore, the preregistered instruction to invoke the final split once was not literally followed. No pipeline code or settings were changed based on test outcomes, and the incomplete/diagnostic outputs are not included in the measured results. The reported metrics come from the subsequent full 100-document run using the frozen code and settings. In light of the procedural deviation, treat this as exploratory real-data validation and use a fresh holdout for confirmatory claims.

The application, production OCR behavior, API, and frontend are unchanged. Raw CORD images, annotations, private path/hash manifest, and raw per-document benchmark JSON/Markdown remain outside the project and checkpoint. The redacted aggregate reports are included as requested.

## Reproducibility hashes

These SHA-256 values identify the exact application, experiment code, converter, and frozen configuration captured by the completed run.

| File | SHA-256 |
|---|---|
| `backend/app/services/invoice_extraction_service.py` | `69751fa95c087203455000ff70c32effdc0a077f3675a0ba8be1963d8cfe96c9` |
| `backend/app/services/invoice_ocr_service.py` | `4a6b16739703f40856487dc40b9caf4e5eb59db1c975943d6b25ff64a86c312a` |
| `backend/app/services/invoice_preprocessing_service.py` | `65db33913fcaa925e17eea67c30f749d0dd3afad28cb92526fcff8478f3da732` |
| `backend/experiments/ocr_phase9d/adaptive.py` | `a9c62b29a19c6df1335d31d1439075bb8e0cbbd1906bc1d6aeea02aeac20e664` |
| `backend/experiments/ocr_phase9d/baseline.py` | `0ea160071411f356fa8d33bba2987533d2b11b24a158bfe9f81c4ba2807228a1` |
| `backend/experiments/ocr_phase9d/document.py` | `19b0bd07a99d9c9ab4ff39e7a25c6cc70c07395c2e7f4e8ce755ca6039029c4a` |
| `backend/experiments/ocr_phase9d/field_extraction.py` | `fdd577aa1ea0f2fa19368ce695290e6c47667f588abaea31412709b9ae2f96fb` |
| `backend/experiments/ocr_phase9d/metrics.py` | `7e7f8ddc9b06d0f383c17ad3d7af75b297434800c2eb5e4e87e9e8c0555a87cd` |
| `backend/experiments/ocr_phase9d/quality.py` | `1d2479fee14f4692a91c3a5d8c566f51002cde814d42f17b08fb75d80781bb83` |
| `backend/experiments/ocr_phase9e1/frozen_config.json` | `7ad34ea47fb03bf25086a895fff14a0ca45a9badc31921b9844170850b069ca3` |
| `backend/experiments/ocr_phase9e1/local_dataset.py` | `acadca03ecef3d1d981d9e1a063b9462d16e1da5f097ce45ffac0ba683461931` |
| `backend/experiments/ocr_phase9e1/run_benchmark.py` | `cf041880eb9ca03eab3f06dd9e8adc58e68b1bf38ab633c5d9a69d6e26e2d5a8` |
| `backend/experiments/ocr_phase9e1/runner.py` | `ff41507e274b6487d9c0b1a5eaf06017fff12ede59e6294019192609115fc062` |
| `backend/experiments/ocr_phase9e2/convert_cord_v2.py` | `d18e9a0dddb4bac493126077ef86f175f91ee3a2c9c57c742950c2a55ba1cbe0` |

## Interpretation and limitations

The primary adaptive arm has lower CER/WER and higher candidate exact-match scores than the baseline on this CORD test set, with paired intervals that do not cross zero. It is also substantially slower, with higher p95 latency, so the result is a measured accuracy/latency trade-off—not a general or deployment-ready superiority claim. The secondary ranker raised candidate coverage and exact match, but not OCR text accuracy; it also does not solve tax extraction here.

CORD is a curated Indonesian receipt benchmark, not a production invoice dataset. It offers no number/date labels, only 40 tax labels, and only 100 final documents. The frozen recognizer is the application's English model and is not adapted to Indonesian. Text references are reconstructed from annotated boxes. CPU-only sandbox timing is not an application deployment SLA. Larger, independently sourced, language/domain-matched and invoice-labeled validation is required before making a production decision.

Earlier Phase 9D synthetic degradation results and fixture-based tests are not real-document accuracy and are not used in these conclusions.
