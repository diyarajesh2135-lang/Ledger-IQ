# Phase 9E.1 results report — no real-data evaluation performed

## Status

**Real invoice/receipt evaluation has not been performed.** The available upload area contained checkpoint archives and instruction files only; no authorized real invoice or receipt documents or ground-truth annotations were supplied. This phase therefore reports no real-data OCR accuracy, latency, failure rate, confidence interval, or adaptive-versus-baseline conclusion.

Per the requested fallback, the local import/validation and paired benchmark code is tested with temporary generated image/PDF fixtures and fake OCR results. These tests verify input validation, page pairing/order, metrics, failure retention, privacy-safe reporting, and output protocol. They are software tests, **not** OCR accuracy measurements and must not be quoted as real-world performance.

## Benchmark readiness

The deliverable includes a local CSV importer/validator; image and multipage PDF support; validation for duplicate IDs, missing files, unsupported extensions, unsafe paths, dates, and monetary amounts; explicit unavailable fields; paired baseline/adaptive/ranker evaluation using a single existing `InvoiceOCRService`; per-document anonymized comparisons; aggregate CER, WER, field exact match, total extraction accuracy, latency, and failure rate; deterministic paired bootstrap intervals when `n >= 5`; and type/quality subgroup suppression below the prespecified sample threshold.

The final-split settings are frozen in `backend/experiments/ocr_phase9e1/frozen_config.json`. A future run must use authorized data, keep raw documents and result artifacts outside the source tree, follow the acquisition guide, and preserve the recorded source/config hashes. The benchmark output intentionally omits OCR text, ground-truth text, predicted monetary values, paths, and original IDs. Each annotation row explicitly identifies its origin as `real` or `fixture`; fixture-origin runs are rejected by the CLI unless explicitly allowed and are never labeled real-data evaluation.

For data minimization, the new checkpoint archive excludes inherited `backend/data` runtime payloads (processed transaction files, audit/security outputs, and generated report PDFs) plus `backend/logs`; only `.gitkeep` placeholders are retained. Existing project source and Phase 9D experiment result artifacts remain included. The original Phase 9D checkpoint archive was not modified.

## Workflow and regression validation

- **19 Phase 9E.1 tests passed** using temporary generated image/PDF fixtures and a fake OCR service. Coverage includes schema/value/path checks, explicit unavailable labels, provenance enforcement, PDF page order, paired metrics, output redaction, frozen configuration, uncertainty calculation, and retained failures.
- **55 targeted regression tests passed, 1 skipped** across Phase 9D OCR, Phase 9E.1, invoice OCR integration, invoice services, and invoice API. The skip is environment/fixture-dependent; pytest emitted one existing Starlette deprecation warning.
- Validator, importer, and benchmark CLI help entry points imported successfully.
- **The complete backend suite and pretrained PaddleOCR inference benchmark were not rerun in this phase.** No model-based or real-document accuracy results are included.

## Interpretation

No claim is made that the adaptive pipeline is superior. Superiority remains untested on real invoices or receipts. Any future conclusion must be limited to the paired documents actually evaluated, account for failures and field-specific denominators, and consider the sample's representativeness and uncertainty.
