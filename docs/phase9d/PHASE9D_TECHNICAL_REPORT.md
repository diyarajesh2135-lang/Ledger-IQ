# Phase 9D Technical Report — Adaptive Invoice OCR Experiments

**Status:** Complete experimental checkpoint. The warmed same-engine synthetic benchmark and full backend regression suite are complete; SROIE was not run because no authorized local copy was available. No production OCR code has been changed.

## Executive summary

Phase 9D is added as a separate experimental package under `backend/experiments/ocr_phase9d/`, with its own tests, data manifest, benchmark outputs, and documentation. The Phase 9C checkpoint is the base: **all 864 inherited files were verified byte-for-byte identical** after tests, and the source checkpoint archive remains unchanged. Production OCR, preprocessing, extraction, API, storage, and financial logic are imported as baselines but not edited.

The work adds (1) multi-signal image-quality measurements, (2) conditional preprocessing with an original-image copy and operation trace, (3) a multi-feature field-candidate ranker with explicit review escalation, (4) a same-recognizer three-arm evaluation CLI, (5) a local SROIE annotation reader, and (6) deterministic tests and degradation fixtures. It does **not** train or fine-tune a recognition model.

## Dataset access and scope

The official SROIE download page says registration is required for download-section access; the public page describes registration as an expression of interest [3]. The official task page describes scanned receipts, OCR boxes/transcripts, and key-information annotations for `company`, `date`, `address`, and `total` [2]. The official overview notes 1,000 images, with 600 in trainval and 400 in test, and describes privacy blurring [1]. The public pages reviewed do not state an explicit dataset reuse/redistribution license. Portal registration was not submitted, and no gated data or third-party mirror was accessed.

No SROIE files or portal credentials were available in the workspace. Consequently the measured run is limited to (a) a reproducible OpenCV-generated fixture matching the existing project OCR smoke test and (b) separately labeled synthetic degradation variants. These are engineering checks, not representative scanned-document data, and no real-world accuracy claim is made. For SROIE, invoice-number, subtotal, tax-component, and currency accuracy cannot be scored from the published key-field annotation schema without separate authorized labels. See [`SROIE_ACQUISITION.md`](SROIE_ACQUISITION.md).

## Protocol and fair comparison

Each input is evaluated through three arms:

| Arm | Preprocessing | Recognition | Field extraction | Purpose |
|---|---|---|---|---|
| Baseline | Existing production `preprocess_image` | Existing `InvoiceOCRService` / pretrained PaddleOCR | Existing production `extract_invoice` | Reference |
| Adaptive preprocessing | Experimental quality-guided preprocessing | Same OCR service instance/model and language | Existing production `extract_invoice` | Isolate preprocessing impact |
| Adaptive + field ranker | Same adaptive image and reused adaptive OCR output | Same OCR output as preceding arm | Experimental candidate ranker | Isolate extraction impact |

Text metrics use normalized CER/WER, preserving punctuation and decimal points. Field results include candidate coverage/exact match and separately report accepted exact match after review gating. The OCR service is warmed on both baseline and adaptive image paths before timed cases; initialization/download time is recorded separately. The benchmark reports per-case latency, failure rate, field denominators, arithmetic-check rate when all necessary values exist, and process-level peak RSS. Measurements on the synthetic cases are descriptive only.

The source split and per-case image/annotation mapping are deterministic. SROIE loading is local-only, requires paired OCR/entity annotations by file stem, and fails if selected images are missing pairs; the benchmark never downloads files.

## Image-quality signals and conditional treatment

The quality analyzer records pixel dimensions (not inferred DPI), grayscale brightness/contrast and percentile range, Laplacian-variance blur indicator, broad tile-mean variation, high-frequency residual MAD, and Hough line skew angle/support. The signals are explicitly heuristic: text density and document layout can affect contrast, blur, local illumination, and noise estimates.

Default thresholds in `QualityThresholds` are **starting heuristics, not universal standards**: minimum short edge 600 px; contrast standard deviation 28/255 (severe 18/255); tile illumination standard deviation 18/255; residual-noise MAD 3/255; blur indicator 45; deskew angles 1–8 degrees with support confidence at least 0.36. Adaptive settings cap upscaling at 1.65x, target a 900-pixel short edge, and cap a dimension at 3,000 px. Low blur may trigger a mild 0.45 unsharp mask only if noise is below its threshold; high residual noise triggers mild non-local-means denoising; low contrast triggers CLAHE; severe low contrast can additionally trigger adaptive thresholding; skew correction requires the angle and support conditions above; uneven illumination triggers contrast enhancement. Clean pages are not thresholded/upscaled/sharpened by default. Each page retains its untouched decoded image and records the executed operations; an exception returns an exact copy of the original image. Physical DPI is left unknown unless trustworthy metadata exists.

Perspective correction is **disabled**. No validated high-confidence page-boundary detector is implemented; the fallback is to preserve the original perspective rather than risk a destructive warp.

## Experimental field extraction

The experimental parser ranks field candidates using OCR-token confidence, field-label/keyword match, format validity, same/adjacent-line relationship, and arithmetic consistency as weak support for total only. Targets are vendor, invoice number, date, subtotal, CGST, SGST, IGST, total tax, total amount, and currency. Repeated identical evidence is deduplicated; distinct close candidates remain competing evidence. Date ambiguity (for example, a numeric day/month order that has two valid parses), a bare `$` currency symbol, low OCR confidence, low candidate score, small winner margin, or no candidate is explicitly marked for human review.

The weighted score is the sum of these feature contributions (maximum 1.00); unsupported features have weight zero for that field:

| Field(s) | OCR confidence | Label/keyword | Format validity | Spatial proximity | Arithmetic support |
|---|---:|---:|---:|---:|---:|
| Vendor | 0.30 | 0.00 | 0.40 | 0.30 | 0.00 |
| Invoice number | 0.30 | 0.32 | 0.25 | 0.13 | 0.00 |
| Invoice date | 0.28 | 0.30 | 0.28 | 0.14 | 0.00 |
| Subtotal, CGST, SGST, IGST, total tax | 0.28 | 0.34 | 0.24 | 0.14 | 0.00 |
| Total amount | 0.27 | 0.30 | 0.20 | 0.13 | 0.10 |
| Currency | 0.28 | 0.35 | 0.27 | 0.10 | 0.00 |

These are explicit engineering weights, not fit on a labeled training set. Feature contributions and raw OCR confidence are included in candidate outputs for inspection.

Default review gates are candidate score <0.60, winner margin <0.08, and OCR confidence <0.35. The arithmetic tolerance is configurable (default max of $0.02 and 0.001% of total); it is supporting evidence only and does not prove a field is correct. Candidate scores are ranking scores—not calibrated probabilities—and are never represented as such.

## Synthetic experiments and measured results

The final run completed all **9/9 cases** (one project fixture plus eight one-template synthetic degradations), with **zero OCR/comparison failures**. It used PaddleOCR 3.7.0 / PaddlePaddle 3.3.1 through the existing English `InvoiceOCRService`; no model was trained. The same service/model instance was used for every arm. The recognizer was warmed on both preprocessing paths before measurements; its **25.60-second warm-up** is reported separately. The process peak RSS, including the OCR model, was **2,596.04 MB**.

| Input group and arm | Cases / labeled fields | CER | WER | Candidate coverage | Candidate exact match (all labels) | Accepted exact match (non-review labels) | Review rate | Mean time per case |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Existing project fixture — production baseline | 1 / 4 | 31.51% | 50.00% | 75.00% | 25.00% | 33.33% (1/3) | 25.00% | 6.96 s |
| Existing project fixture — adaptive preprocessing + production extractor | 1 / 4 | 0.00% | 0.00% | 100.00% | 100.00% | 100.00% (4/4) | 0.00% | 7.42 s |
| Existing project fixture — adaptive preprocessing + experimental ranker | 1 / 4 | 0.00% | 0.00% | 100.00% | 100.00% | 100.00% (4/4) | 0.00% | 7.42 s |
| Controlled synthetic degradations — production baseline | 8 / 64 | 17.32% | 21.59% | 82.81% | 76.56% (49/64) | 92.45% (49/53) | 17.19% (11/64) | 20.93 s |
| Controlled synthetic degradations — adaptive preprocessing + production extractor | 8 / 64 | 0.00% | 0.00% | 100.00% | 100.00% (64/64) | 100.00% (64/64) | 0.00% | 21.87 s |
| Controlled synthetic degradations — adaptive preprocessing + experimental ranker | 8 / 64 | 0.00% | 0.00% | 100.00% | 100.00% (64/64) | 100.00% (64/64) | 0.00% | 21.87 s |

Accepted exact match is conditional on a value not being sent for review; the candidate exact-match column is the full labeled denominator. On the eight controlled cases, the production baseline exact counts by field were vendor 6/8, invoice number 6/8, date 6/8, subtotal 6/8, CGST 6/8, SGST 6/8, total amount 5/8, and currency 8/8; both adaptive arms scored 8/8 on each. For the eight-case group the observed p95 was 26.16 s (production) and 28.63 s (each adaptive arm); with only eight cases, this is the slowest observed case, not a reliable tail-latency estimate. Timings include preprocessing, two matched OCR invocations per comparison (adaptive OCR is reused by the two adaptive extraction arms), and the relevant extractor; cold initialization is excluded. The fixture results are not independent data points.

**Interpretation:** The adaptive images produced exact text and fields on these synthetic cases, while the production-preprocessing baseline missed text/fields on several degraded copies. This is a promising software-behavior check, **not evidence of real invoice accuracy or expected production gains**. The production extractor and new ranker had identical measured exact-match results on adaptive OCR for both groups; this run demonstrates no incremental extraction-accuracy gain from the new ranker. Its benefit here is explicit scores, candidate evidence, and review reasons. Quality thresholds were exercised against the controlled variants, not tuned or validated on a held-out real-document set.

## Validation

Pre-change regression baseline in the isolated copy: the existing invoice services/API/integration tests reported **18 passed, 1 skipped**. After Phase 9D changes, those invoice tests plus the new fixture suite reported **36 passed, 1 skipped**. The complete backend suite reported **187 passed, 1 skipped, 5 warnings** in 158 seconds. The one skip is the existing opt-in pretrained OCR integration test; warnings were non-failing third-party/deprecation or test-plot warnings. Test-generated runtime data was restored, and the inherited-file comparison found no missing or changed Phase 9C files.

Validation also checks that original input pixels remain unchanged, transformations are selective, skew reduces on the synthetic rotated fixture, low-confidence/ambiguous fields are escalated, SROIE annotations are paired, and multipage PDF order is retained. No benchmark result is accepted as evidence if dependencies, annotations, or labels are missing.

## Limitations and next steps

- SROIE is receipt data with only a subset of the invoice fields requested here; it does not validate invoice-number or tax extraction.
- The current fixtures are generated from OpenCV fonts with known text, so they are materially easier and less variable than real scanned, photographed, multilingual, or damaged documents.
- Only one base synthetic invoice layout is degraded; these cases are not statistically independent and should not be used for confidence intervals or generalization claims.
- Blur, noise, skew, and illumination thresholds should be calibrated on an authorized representative validation set, with transformations evaluated for subtle decimal/identifier damage before any operational adoption.
- New candidate-score weights and thresholds need a labeled calibration set and human-review study before they could be treated as confidence probabilities; they are not.
- The experimental branch is not wired into any API endpoint or production processing path.

## References

[1] [ICDAR 2019 SROIE challenge overview](https://rrc.cvc.uab.es/?ch=13) — dataset description and privacy blurring.

[2] [SROIE tasks and annotations](https://rrc.cvc.uab.es/?ch=13&com=tasks) — OCR transcripts and key-information field schema.

[3] [SROIE downloads](https://rrc.cvc.uab.es/?ch=13&com=downloads) — registration notice for download access.

[4] [RRC participant portal](https://rrc.cvc.uab.es/?com=contestant) — public login/new-user landing page; no account was created.

Access pages reviewed on 2026-10-14.
