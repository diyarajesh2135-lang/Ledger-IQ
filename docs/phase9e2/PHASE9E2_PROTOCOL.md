# Phase 9E.2 preregistered protocol

## Scope and source

This phase evaluates the existing Phase 9D adaptive preprocessing on **real receipts** from the public CORD v2 release, not on invoices. CORD is an Indonesian receipt dataset from NAVER CLOVA with box/text and semantic annotations. The dataset is pinned to revision `7f0115a4b758a71d6473b8d085751692da2fef98`; shard checksums and license are recorded in [`CORD_V2_SOURCE_AND_LICENSE.md`](CORD_V2_SOURCE_AND_LICENSE.md) and `backend/experiments/manifests/cord_v2_phase9e2_manifest.json`.

The final test split has 100 documents; the validation shard has 100 development documents. All 100 test receipts have complete annotated text. The final usable field-label denominators after the documented, deterministic source-format conversion are: invoice/receipt number 0/100 and date 0/100 (not labeled by CORD), subtotal 64/100, tax 40/100, and total 95/100. These blank/unavailable labels are excluded from only that field's accuracy denominator, never filled by inference. Invalid/multivalued source amounts remain blank. The development shard was used to verify importing and schema compatibility only; no CORD-specific model or threshold tuning was conducted.

## Frozen settings and test-set discipline

Use the exact Phase 9E.1/Phase 9D frozen configuration unchanged:

- Config: `backend/experiments/ocr_phase9e1/frozen_config.json`
- Protocol ID: `phase9e1-frozen-v1`
- SHA-256: `7ad34ea47fb03bf25086a895fff14a0ca45a9badc31921b9844170850b069ca3`
- Converter source SHA-256 before final inference: `d18e9a0dddb4bac493126077ef86f175f91ee3a2c9c57c742950c2a55ba1cbe0`
- No preprocessing, OCR, extraction, threshold, review-gate, or model override flags are used.
- The CORD `test` split is run once as the final evaluation. Do not adjust code or settings based on its outcomes. The conversion rules are source/schema rules, fixed before OCR inference, and applied uniformly to both splits.

The pinned default language remains the existing application's PaddleOCR English model. It is not retrained or fine-tuned. The same local `InvoiceOCRService` instance, recognition engine, and language are used across the baseline and adaptive arms. A synthetic warm-up is excluded from per-document latency.

## Matched arms

1. **Primary baseline:** unchanged production `preprocess_document` + production `extract_invoice`.
2. **Primary adaptive comparison:** Phase 9D `adaptive_preprocess_document` + the same production `extract_invoice`.
3. **Secondary arm:** the same adaptive images and OCR results + Phase 9D experimental field ranker. It is reported separately and does not alter the primary preprocessing comparison.

The primary contrast is adaptive minus baseline; holding field extraction constant isolates the preprocessing change. Every valid document remains in each arm's denominator. Read/render/preprocess/OCR/extraction failures are retained as explicit failures; no difficult row is silently dropped.

## Ground-truth conversion and metrics

- CORD `valid_line` annotated words are grouped by `row_id`, ordered by geometry top-to-bottom and left-to-right, and reassembled as the text reference. CER/WER use the inherited NFKC, case-folded, whitespace-normalized definitions; punctuation remains significant.
- `gt_parse.sub_total.subtotal_price`, `gt_parse.sub_total.tax_price`, and `gt_parse.total.total_price` map to Phase 9E.1 subtotal, total tax, and total amount. Source-labeled Indonesian Rupiah formats are converted only by the documented rules: optional leading `Rp`, exact three-digit period grouping, and unambiguous one/two-digit comma decimals. Values outside these rules remain unavailable. This annotation conversion does not change the OCR pipeline.
- Report micro CER/WER; field candidate exact-match accuracy; total exact-match accuracy; mean/p95 latency; and failure rate. Per-document records include the paired arm metrics and deltas with pseudonymous keys. Text, field values, raw IDs, and local paths are not serialized.
- Bootstrap 95% percentile intervals use 4,000 resamples of paired per-document deltas with a fixed seed; estimate intervals only with at least 5 valid pairs. Document type and quality-condition metrics are shown only at `n >= 5`; smaller strata display counts only. Overlapping quality tags are not independent groups.

## Allowed conclusions

Results describe this 100-document Indonesian receipt test set, its available labels, exact conversion, selected OCR engine, and frozen source/config hashes only. The pipeline's default English recognizer is not a language-adapted Indonesian OCR model. Low field-label coverage, dataset size/domain, reference-token reconstruction, CPU/runtime variability, and test-set representativeness limit external inference. No result alone establishes expected production accuracy or pipeline superiority. This is an experiment only; production OCR, APIs, and application behavior remain untouched.
