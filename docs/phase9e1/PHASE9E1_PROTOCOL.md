# Phase 9E.1 protocol

## Existing implementation reused

This phase extends the Phase 9D experiment without editing its files or production services. The baseline uses the unchanged application `preprocess_document`, `InvoiceOCRService`, and `extract_invoice`. The adaptive arm uses Phase 9D `adaptive_preprocess_document` and the same production extractor. A third, secondary arm reuses the *same adaptive OCR results* with Phase 9D `extract_invoice_fields`; it separates the candidate ranker from the preprocessing comparison. All pages from the same source document are processed in original order, and the same service instance, language, and PaddleOCR model serve every arm.

## Annotation contract and field mapping

The importer reads one UTF-8 CSV row per image/PDF, requires an explicit `document_origin` of `real` or `fixture`, unique IDs, and a safe relative file path, and validates that every referenced file exists and uses a supported extension. It rejects malformed CSV rows, duplicate document IDs or duplicate file references, unsafe paths/symlink escapes, unrecognized origins/types/splits, ambiguous dates, and non-decimal/non-finite/out-of-range amounts. Missing labels remain `null` and are not imputed. A blank `reference_text` is permitted for a genuinely text-empty page; the column itself is required. The CLI refuses fixture-origin rows unless `--allow-fixtures` is explicitly supplied, and marks fixture runs as non-real workflow tests.

CSV fields map as follows:

| CSV column | Evaluation field | Canonical comparison |
|---|---|---|
| `invoice_number` | `invoice_number` | whitespace removed, case-folded |
| `date` | `invoice_date` | ISO calendar date |
| `subtotal` | `subtotal` | decimal rounded/formatted to two places |
| `tax` | `total_tax` | decimal rounded/formatted to two places; components may be summed if no explicit total-tax candidate exists |
| `total` | `total_amount` | decimal rounded/formatted to two places |

Text uses the inherited Phase 9D CER/WER definitions (Unicode NFKC, case-folded, whitespace-normalized; punctuation retained). Field exact-match is candidate exact match and therefore includes an exact value even when review is requested; the report also carries the inherited review-gated accepted metric. Total extraction accuracy is exact match on annotated totals only.

## Primary outcomes and paired estimates

The primary comparison is `adaptive_preprocess_plus_production_extractor` minus `baseline_production_preprocess_plus_production_extractor`, which holds the field extractor fixed. The secondary comparison is the adaptive candidate ranker against the same baseline. Per-document results include CER, WER, field exact-match share, total exact-match status, processing latency, page counts, failures, and paired deltas. Aggregate reports include micro CER/WER, field-level exact-match denominators, total exact-match, mean/p95 latency, and failure rate.

For at least 5 paired documents, the runner estimates 95% percentile bootstrap intervals from 4,000 resamples of paired document-level deltas using a deterministic seed. These intervals are macro document-level uncertainty summaries, not a guarantee of population representativeness. Below 5 pairs the point estimate and pair count remain visible but no interval is calculated. Document-type and quality-condition groups show metrics only at `n >= 5`; smaller groups show counts only. Quality tags may overlap, so quality-group samples are not independent.

## Failures and privacy

Every valid annotation row stays in the denominator. A read, render, preprocessing, OCR-page, or extraction failure is retained with a failure code and page count; successful pages may still contribute partial OCR text, while missing pages contribute empty text. The report never silently drops a difficult document. Documents are internally sorted by private ID and emitted as deterministic `doc-0001`, `doc-0002`, etc. Source paths, IDs, OCR/ground-truth text, predicted financial values, and image pixels are not serialized. Errors are represented by stage and exception type, not exception messages.

## Frozen settings and split discipline

`backend/experiments/ocr_phase9e1/frozen_config.json` locks the Phase 9D default quality thresholds, adaptive operations, ranker review gates, and 200-DPI PDF rendering. The runner exposes no threshold/weight override. Every result records the configuration hash and hashes of the runner, importer, inherited Phase 9D modules, and production OCR/preprocessing/extraction source. Use development rows for exploratory work; freeze code/config and annotations before `--split final`. Do not tune against final-split outcomes.

## What the result can establish

The benchmark can describe only the supplied authorized documents, their annotations, the selected split, and the recorded environment/config/source hashes. Small or unrepresentative samples do not establish expected production accuracy or superiority. This work does not change API behavior, integrate the experimental pipeline, train a recognizer, or upload documents.
