# India-first financial-document data: acquisition and annotation plan

## Current status

**No authorized Indian invoice/receipt corpus was present in the inspected workspace.** The available CORD v2 corpus is an Indonesian receipt dataset. It supports limited OCR diagnostics only; it cannot substantiate Indian GST, accounting, or Indian-document accuracy. Therefore, no real Indian-document OCR evaluation was performed in this phase. This is an acquisition blocker, not a negative accuracy result.

The annotation contract is provided in [`indian_document_annotation.schema.json`](./indian_document_annotation.schema.json). It is a template only and contains no document data.

## Acquisition requirements

1. Obtain written authorization or a license that explicitly permits local OCR research, annotation, derived metrics, and the intended retention period. Record its private reference in the local manifest; do not put the authorization record in a checkpoint.
2. Prefer documents voluntarily supplied by Indian businesses or CAs with a documented lawful basis and permission. For public datasets, verify the dataset revision, license, allowed use, and whether redistribution of derived artifacts is permitted.
3. Collect a representative range of GST invoices, bills of supply, receipts, credit/debit notes, scans, digital PDFs, languages/scripts, layouts, and image-quality conditions. Record provenance and limitations; do not present a convenience sample as representative of all Indian businesses.
4. Keep raw documents, references, GSTINs, addresses, transaction amounts, and authorization evidence in a restricted local directory outside the source tree. Do not upload raw documents to external services or include them in any checkpoint/archive.
5. Minimize data. If redaction is necessary, keep the redaction policy and affected fields in the manifest; do not use redacted documents to score fields that were removed. Retain only for the authorized period and securely delete when required.
6. A document is eligible for benchmarking only when `authorization_status` is `authorized`, its local file is present, and its provenance is recorded. Unknown or pending authorization means exclude from OCR execution, not silently treat as authorized.

## Annotation instructions

- Annotate what is visible on the document, not what a business process or statute would normally require.
- Preserve `raw_value` exactly as printed. Put normalization in a separate `normalized_value`; do not replace raw OCR/reference text with a normalized interpretation.
- Use the status values explicitly: `available`, `unavailable`, `not_present`, `not_applicable`, `ambiguous`, or `unreadable`. OCR's failure to detect a field is not evidence that the field is absent from the document. Only a human review of the relevant page can mark `not_present`.
- Never infer a missing tax value from other numbers. If the tax is not printed or cannot be read, mark it unavailable/ambiguous. Do not treat a mathematically derived amount as a source transcription.
- Normalize currency to a decimal string only when separators and signs are unambiguous. Preserve Indian grouping in `raw_value`; record negative signs and parentheses. Do not silently repair OCR confusions such as `O/0`, `S/5`, or comma/decimal-point ambiguity.
- Normalize a date to `YYYY-MM-DD` only when the printed date is unambiguous. Otherwise mark it ambiguous and retain the exact printed form locally.
- Annotate CGST, SGST, UTGST, IGST, cess, discounts, other charges, taxable value, and total separately where present. Do not assume a tax component is required or zero.
- Preserve line-item order. Annotate HSN/SAC and e-invoice/QR-related values only when technically readable and the source is authorized for that processing. A QR payload is sensitive document data and remains local.
- Attach page number and normalized bounding box for each available field. Use empty evidence only for statuses that do not claim an observed value.
- Track annotator/reviewer state in a separate private adjudication log if identities are sensitive. Use a second independent review for high-impact financial fields; adjudicate disagreements before evaluation.

## Split and leakage controls

- Keep documents from the same supplier, issuer, template family, or near-duplicate batch in a single split. Use cryptographic or perceptual duplicate checks locally and keep any identifying map private.
- Use `development` for schema, parser, preprocessing, and threshold development. Do not inspect or tune on `final`.
- Reserve a fresh, authorized Indian holdout. Before opening it, freeze and hash source revision, config, label conversion, exclusions, metrics, and statistical procedure.
- The old Phase 9E.2 CORD final split is historical and exploratory for the requested tax diagnostic; it is not a new confirmatory holdout.
- Report document-level coverage and failures, exact amount accuracy, field exact match, candidate coverage, text CER/WER, completion, latency, and paired uncertainty. Suppress fine-grained subgroup claims when sample counts are too small.

## Import and privacy workflow

The inherited Phase 9E.1 local importer accepts images and PDF files and validates relative paths, duplicate IDs/files, missing files, dates, and monetary fields. Run its validator against a **private local data root** and an annotation file stored outside the repository. The India-specific JSON schema adds field-level availability and evidence/provenance requirements; it does not authorize uploading data.

After import, keep OCR output, annotation text, document IDs, paths, and raw values in memory or in access-controlled local files outside the project tree. Export only pseudonymous aggregate metrics and the code/config/source hashes. Before archiving, inspect the complete archive manifest for raw images, private annotations, local paths, IDs, reference text, predicted values, and credentials.

## Acquisition blocker and next step

The immediate blocker is the absence of an authorized, annotated Indian document set in this workspace. The next step is for the project owner to supply or authorize such a dataset under the policy above. Until then, India-specific findings are limited to unit tests and an evaluation plan; CORD v2 results remain Indonesian OCR research only.
