# Phase 9E.2: CORD v2 real-receipt validation

This package contains a deterministic converter for the pinned, public CORD v2 validation/test Parquet shards. It exports their PNG bytes without recompression, rebuilds OCR reference text from `valid_line` word annotations, maps only explicitly labeled financial fields, and leaves invoice number/date unavailable because CORD does not label them. The original CORD repository identifies the dataset as Indonesian receipts; the converter therefore normalizes only documented, unambiguous Rupiah forms (`Rp` prefix, complete three-digit period grouping, and a one/two-digit comma decimal). Malformed or ambiguous values stay unavailable and are counted. The converter reuses the Phase 9E.1 CSV contract and frozen OCR benchmark; it does not call a remote service or alter production behavior.

Install the optional converter dependency if needed:

```bash
python3 -m pip install -r backend/experiments/ocr_phase9e2/requirements.txt
```

After acquiring the exact shards listed in [`CORD_V2_SOURCE_AND_LICENSE.md`](../../../docs/phase9e2/CORD_V2_SOURCE_AND_LICENSE.md), convert them locally:

```bash
PYTHONPATH=backend python3 -m experiments.ocr_phase9e2.convert_cord_v2 \
  --source-dir /local-data/cord-v2/source \
  --output-dir /local-data/cord-v2/imported
```

The converter verifies pinned SHA-256 hashes, requires a new output directory outside the checkout, preserves all 200 rows, and writes `images/`, `annotations.csv`, and a metadata-only `cord_v2_import_summary.json`. Raw image bytes and annotations must remain outside the checkpoint archive. Run the final evaluation with the unchanged Phase 9E.1 command and configuration; see [`docs/phase9e2/`](../../../docs/phase9e2/).

Unit tests use small synthetic CORD-like records and never require public receipt files. The optional Parquet dependency is isolated from production backend requirements.
