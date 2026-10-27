# Phase 9E.1 local OCR validation

Experimental, local-only benchmark tools. They reuse the Phase 9D adaptive pipeline and the unchanged application PaddleOCR service, preprocessing, and extraction implementations. Nothing in this package is connected to an API route.

Start with [`docs/phase9e1/REAL_DOCUMENT_ACQUISITION_GUIDE.md`](../../../docs/phase9e1/REAL_DOCUMENT_ACQUISITION_GUIDE.md), copy the blank CSV template from `backend/experiments/manifests/phase9e1_annotation_template.csv` into a secure local folder, and fill it without copying documents into this repository.

Commands from the project root:

```bash
PYTHONPATH=backend python3 -m experiments.ocr_phase9e1.validate_dataset \
  --data-root /secure/local/docs --annotations /secure/local/annotations.csv --split final

PYTHONPATH=backend python3 -m experiments.ocr_phase9e1.run_benchmark \
  --data-root /secure/local/docs --annotations /secure/local/annotations.csv \
  --split final --output /secure/local/phase9e1-results
```

The validator and runner only read referenced local image/PDF files. Every row must set `document_origin=real` or `fixture`; the runner refuses fixture rows unless `--allow-fixtures` is explicit and labels those outputs as software-only, not real evaluation. The runner refuses data or result locations inside the checkout, uses the locked `frozen_config.json`, computes a same-document baseline/adaptive comparison with one PaddleOCR service instance, preserves failed cases, and omits OCR/annotation text, financial predictions, source paths, and original IDs from report outputs. The optional importer writes a private metadata manifest (IDs, paths and file hashes) only where the caller explicitly directs it:

```bash
PYTHONPATH=backend python3 -m experiments.ocr_phase9e1.import_dataset \
  --data-root /secure/local/docs --annotations /secure/local/annotations.csv \
  --split final --manifest-out /secure/local/private-import-manifest.json
```

Use `--split development` for any experimentation. The `final` split defaults to the committed settings and there are no CLI options to alter thresholds. Do not change the frozen config, OCR source, field weights or review gates after inspecting final-split outcomes; the run records hashes for reproducibility.

Tests use temporary generated images/PDFs and fake OCR outputs only to exercise code paths. They are not accuracy measurements. See [`docs/phase9e1/PHASE9E1_RESULTS_REPORT.md`](../../../docs/phase9e1/PHASE9E1_RESULTS_REPORT.md) for the current no-real-data status.
