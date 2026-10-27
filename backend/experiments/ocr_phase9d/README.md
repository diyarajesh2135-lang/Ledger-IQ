# Phase 9D OCR experiments

This package is isolated from production services. It adds configurable document-quality analysis, quality-triggered image preprocessing, OCR-field candidate ranking, and a matched benchmark driver. It does not replace or modify `app.services.invoice_ocr_service`, `invoice_preprocessing_service`, or `invoice_extraction_service`.

## Reproducible commands

From the project root:

```bash
PYTHONPATH=backend python3 -m pytest backend/tests/experiments/test_ocr_phase9d.py -q
PYTHONPATH=backend python3 -m experiments.ocr_phase9d.run_benchmark \
  --source both \
  --output backend/experiments/results/phase9d_ocr
```

The `both` mode evaluates (a) a deterministic copy of the project’s existing generated PaddleOCR smoke-test image and (b) controlled synthetic blur, low-contrast, skew, uneven-lighting, low-resolution, noise, and faint-amount variants. It uses the project `InvoiceOCRService` and a single service/model instance for each matched comparison. These are **synthetic fixture checks, not real invoice accuracy**.

To evaluate user-acquired annotated SROIE files, after obtaining them through an authorized account and reviewing current terms:

```bash
PYTHONPATH=backend python3 -m experiments.ocr_phase9d.run_benchmark \
  --source sroie --data-root /path/to/authorized/SROIE --split trainval \
  --output backend/experiments/results/phase9d_sroie
```

The reader expects `trainval/images`, `trainval/box`, and `trainval/entities`, pairs by identical file stem, and **fails instead of silently dropping selected images with missing annotations**. It does not download data. See [`SROIE_ACQUISITION.md`](../../../docs/phase9d/SROIE_ACQUISITION.md) for access findings and annotation scope.

## Matched arms

1. Existing production preprocessing + production regex extractor.
2. Adaptive experimental preprocessing + production regex extractor (preprocessing comparison).
3. Adaptive experimental preprocessing + experimental field ranker (extraction comparison using the *same adaptive OCR output*).

The recognizer, language, page input, and PaddleOCR service instance are matched. The candidate score is a ranking heuristic, **not a calibrated probability**; low-confidence, ambiguous, missing, or close competing candidates require review. Arithmetic is only supporting evidence.

## Output

The CLI writes one JSON file with per-case OCR text/field predictions, transformation traces, quality measurements, CER/WER, field coverage and exact match, review rate, arithmetic checks, warmed per-case latency, separately timed model warm-up, process-level peak RSS, dependency versions, and limitations. It does not save synthetic images or bundle the SROIE dataset.
