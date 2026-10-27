# Phase 9D protocol and changelog

## Change boundary

The Phase 9D work is additive. New code is confined to `backend/experiments/ocr_phase9d/`; tests are in `backend/tests/experiments/test_ocr_phase9d.py`; the data manifest is `backend/experiments/manifests/ocr_phase9d_data.json`; outputs are written under `backend/experiments/results/phase9d_ocr/`; documentation is under `docs/phase9d/`. Existing application modules, APIs, previous phase tests/results, and production wiring remain unmodified.

## Change list

- Image-quality feature analyzer: dimensions, brightness/contrast, blur indicator, uneven illumination proxy, high-frequency residual noise, skew angle and heuristic support.
- Adaptive processor: condition-specific mild sharpening, non-local-means denoising, CLAHE, bounded upscaling, conservative adaptive threshold, and skew correction. Each operation is logged; originals are retained; exceptions fall back to original pixels. No page-boundary detector is implemented, so perspective correction is disabled.
- Adaptive image/PDF adapter: processes each PDF page in order and returns page-level traces.
- Candidate field extractor: OCR confidence, label/format, spatial features and limited arithmetic support; repeated evidence deduplicated; ambiguity/low confidence escalated.
- Metrics/benchmark: CER, token-level WER, exact field match, coverage, review rate, arithmetic-check rate, failure rate, latency, and process peak RSS.
- SROIE reader: local annotated split only; expected `images/`, `box/`, `entities/`; pair by stem; no download; missing annotation pairs fail closed.
- Fixtures: existing generated OCR smoke-test recipe and deterministic blur/contrast/skew/lighting/resolution/noise/faint-amount cases.

## Reproduction

```bash
PYTHONPATH=backend python3 -m pytest backend/tests/experiments/test_ocr_phase9d.py -q
PYTHONPATH=backend python3 -m pytest backend/tests/test_invoice_services.py backend/tests/test_invoice_api.py backend/tests/test_invoice_ocr_integration.py -q
PYTHONPATH=backend python3 -m experiments.ocr_phase9d.run_benchmark --source both --output backend/experiments/results/phase9d_ocr
```

The pretrained OCR smoke test in the old suite is opt-in (`RUN_REAL_OCR_TESTS=1`). The Phase 9D benchmark uses the project’s pinned PaddleOCR/PaddlePaddle dependencies and performs no training or fine-tuning.

## Acceptance guardrails

1. Do not compare baseline/adaptive variants with different OCR model, language, or engine instance.
2. Keep production extraction as a comparator while reusing the same adaptive OCR result for the experimental extractor.
3. Do not merge synthetic results into any SROIE/real-document score.
4. Exclude unsupported ground-truth fields from field denominators and state those denominators.
5. Do not claim unrestricted SROIE reuse or redistribute its files; use a locally authorized copy only.
6. Do not wire Phase 9D code into production in this phase.
