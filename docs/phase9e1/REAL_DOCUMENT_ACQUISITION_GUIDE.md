# Real-document acquisition and local handling guide

## Scope and current status

Use only invoices or receipts that you own or are explicitly authorized to process for OCR evaluation. This phase did not acquire, request, or inspect any real invoice or receipt files. The scripts do not fetch datasets, call a document-OCR API, or upload document bytes. For data governed by an on-premises or residency requirement, run the benchmark on that approved computer; the current Manus Sandbox is a cloud workspace, not the user's local device.

A permitted source can be a consented internal evaluation set, documents created for a test program, or a public benchmark that you acquired under its current access and reuse conditions. Check the source's actual terms before using or redistributing it. The [Phase 9D SROIE note](../phase9d/SROIE_ACQUISITION.md) records that the official SROIE download section is registration-gated and its public pages reviewed did not show an explicit redistribution/reuse license. It is not treated here as blanket permission. SROIE also does not annotate all invoice-number or tax fields required by this benchmark.

## Privacy and storage

1. Keep the original documents, annotation CSV, and any private import manifest in a restricted folder outside the project checkout. Do not add them to Git, issue trackers, logs, or the Phase 9E.1 ZIP.
2. Remove or mask only data that policy permits you to redact. If a redaction changes text being scored, apply the same rule to the reference transcription and record the rule in your private study notes.
3. Prefer opaque, non-identifying `document_id` values. Do not use account numbers, card details, personal names, or full invoice numbers as IDs.
4. Configure an approved local PaddleOCR model cache before handling protected documents if network access is prohibited. OCR inference is local; model weights may need to be installed or cached separately. Document contents are not sent to model providers.
5. Choose a private results folder separate from both the checkout and raw-document folder. The runner enforces this. It writes measurements, pseudonymous per-document keys, and failure types only—not source images, paths, original IDs, OCR transcripts, annotation text, or predicted financial values.
6. The optional import manifest contains local IDs, relative file names, and file hashes. Treat it as private metadata and keep it outside the checkpoint.

## Supported local files

The importer accepts `.jpg`, `.jpeg`, `.png`, `.tif`, `.tiff`, `.bmp`, `.webp`, and `.pdf`. PDFs are rendered page-by-page, in order, at the frozen 200-DPI setting using `pdf2image` and Poppler (`pdftoppm`). Keep a corrupt/empty file referenced if you want its failure counted; the benchmark records it instead of removing the case. The validator still rejects missing files, unsafe paths, unsupported extensions, duplicate IDs, malformed annotations, and invalid monetary values.

## Prepare the annotation CSV

Copy the empty [`phase9e1_annotation_template.csv`](../../backend/experiments/manifests/phase9e1_annotation_template.csv) to the secure data folder. It must be UTF-8 CSV with this header:

```csv
document_id,file,document_origin,document_type,split,reference_text,invoice_number,date,subtotal,tax,total
```

One row represents one document (one image or one multipage PDF). `file` is a relative path beneath `--data-root`, such as `receipts/receipt_001.pdf`; absolute paths and `..` traversal are rejected. `document_id` must be unique. Set `document_origin` explicitly to `real` only for authorized real-world documents; use `fixture` only for generated/test documents. The benchmark CLI refuses fixture rows by default and labels any `--allow-fixtures` run as software-only. Use `invoice`, `receipt`, `other`, or `unknown` for `document_type`. Use `development` for any exploratory configuration work and `final` for the frozen evaluation; a blank split is treated as `final`.

Transcribe `reference_text` consistently for every page in reading order. CER/WER comparison uses Unicode NFKC, case-folding, and whitespace normalization; punctuation and decimal points remain significant. Dates must be unambiguous ISO `YYYY-MM-DD`. Monetary cells must be plain decimal amounts such as `1250`, `1250.5`, or `1,250.50`; negative amounts are allowed for credit/refund documents. Leave a field cell empty when it is unavailable or not labeled—do not guess. Empty invoice number, date, subtotal, tax, or total fields are omitted from that field's denominator. The CSV `tax` column represents total tax; the experimental extractor prefers an explicit total-tax value and otherwise may sum recognized CGST/SGST/IGST components. The CSV `total` column is scored against extracted total amount.

Do not put annotation examples containing real text or money into the project template. Use fixture data only in temporary test directories.

## Validate, optionally import metadata, then benchmark

From the project root, validate the final set without loading PaddleOCR:

```bash
PYTHONPATH=backend python3 -m experiments.ocr_phase9e1.validate_dataset \
  --data-root /secure/local/docs \
  --annotations /secure/local/annotations.csv \
  --split final
```

Optionally write a private integrity manifest outside the checkout and data folder:

```bash
PYTHONPATH=backend python3 -m experiments.ocr_phase9e1.import_dataset \
  --data-root /secure/local/docs \
  --annotations /secure/local/annotations.csv \
  --split final \
  --manifest-out /secure/private/phase9e1-import-manifest.json
```

Run the final benchmark with the unchanged frozen Phase 9D settings:

```bash
PYTHONPATH=backend python3 -m experiments.ocr_phase9e1.run_benchmark \
  --data-root /secure/local/docs \
  --annotations /secure/local/annotations.csv \
  --split final \
  --output /secure/private/phase9e1-results
```

`--split development` selects development rows only. The runner has no threshold override flags. Keep the final annotations, preprocessing settings, recognition engine, and source/config hashes fixed before running `final`; do not change thresholds or field weights after inspecting its outcomes. The generated result folder is intentionally outside the checkpoint, so it must be secured and backed up under the same policy as the source set.
