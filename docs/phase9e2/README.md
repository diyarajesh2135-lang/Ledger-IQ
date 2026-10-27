# Phase 9E.2 — Real receipt OCR validation

- [`CORD_V2_SOURCE_AND_LICENSE.md`](CORD_V2_SOURCE_AND_LICENSE.md): verified public source, pinned revision/checksums, license, attribution, and conversion policy.
- [`REAL_RECEIPT_ACQUISITION_AND_RUNBOOK.md`](REAL_RECEIPT_ACQUISITION_AND_RUNBOOK.md): local acquisition, conversion, validation, importer, and benchmark commands.
- [`PHASE9E2_PROTOCOL.md`](PHASE9E2_PROTOCOL.md): preregistered matched-arm and held-out test protocol.
- [`PHASE9E2_RESULTS_REPORT.md`](PHASE9E2_RESULTS_REPORT.md): concise aggregate, field, paired-uncertainty, and subgroup results.
- [`PHASE9E2_TECHNICAL_REPORT.md`](PHASE9E2_TECHNICAL_REPORT.md): full methodology, runtime, result interpretation, test results, and limitations.

The CORD converter, optional Parquet dependency pin, fixture tests, and metadata-only dataset manifest are under `backend/experiments/ocr_phase9e2/`, `backend/tests/experiments/test_ocr_phase9e2.py`, and `backend/experiments/manifests/`. Raw receipt images, annotation CSV, private integrity manifest, and generated per-document benchmark JSON/Markdown remain outside the project and checkpoint archive. Production OCR behavior is unchanged.
