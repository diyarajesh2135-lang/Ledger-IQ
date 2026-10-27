# Phase 9E.3 portable checkpoint handoff

**Checkpoint purpose:** Resume the experimental India-first OCR/compliance work in another Manus account without relying on this session's background jobs or local private datasets.

## Project and preserved history

This archive contains the working project extracted from the completed Phase 9E.2 CORD checkpoint, including the application/backend/frontend and the existing Phase 9A–9E.2 documents and code present in that checkpoint. It does not replace or overwrite the original Phase 9E.2 checkpoint. Phase 9E.2 results remain historical exploratory context, not confirmatory validation.

## Phase 9E.3 work included at checkpoint time

- `docs/phase9e3/INITIAL_ASSESSMENT.md`: initial structure/gap assessment.
- `backend/experiments/ocr_phase9e3/indian_financials.py`: conservative Indian monetary parser for INR/₹, Indian grouping, explicit signs and ambiguity; separate from production behavior.
- `backend/experiments/ocr_phase9e3/financial_checks.py`: arithmetic-only invoice/tax-component checks; unknown values do not default to zero and no legal conclusion is produced.
- `backend/experiments/ocr_phase9e3/india_invoice_schema.py`: draft-only invoice contract with unknown-by-default legal applicability, explicit reviewer facts and evidence provenance.
- `backend/experiments/ocr_phase9e3/indian_annotation_validator.py`: local JSONL annotation validator, authorization and safe-relative-path checks, duplicate checks, and refusal to place raw data/annotations inside the project tree.
- `docs/phase9e3/indian_document_annotation.schema.json` and `docs/phase9e3/INDIA_DATA_ACQUISITION_AND_ANNOTATION.md`: India-specific annotation contract and acquisition/privacy/holdout instructions.
- `backend/experiments/ocr_phase9d/adaptive.py` and `document.py`: experimental-only preprocessing stage timers and a diagnostic-only post-quality-measurement toggle. It preserves transform order; tests check that the toggle produces identical OCR input pixels. Production routes/services were not changed.
- New unit tests under `backend/tests/experiments/test_ocr_phase9e3_*.py`.
- Targeted test run at checkpoint: **51 passed** across Phase 9E.3 monetary parsing, arithmetic, schema/timing and annotation-validator tests. This is unit-test evidence, not OCR accuracy or compliance evidence.

## Research captured

The archive includes the completed official-source research outputs under `docs/phase9e3/research/` (GST invoice/records, IGST/place-of-supply, GSTIN/GST Portal, and e-invoicing). Each record was reviewed against official CBIC/GSTN/NIC/India Code sources accessible on 2026-10-15. Key caveats include:

- GSTIN research confirmed only a 15-character alphanumeric/no embedded special-character syntax check from official guidance; it did **not** verify the commonly repeated component layout or checksum. A local format check must not claim registration or active status; that is a separate official GST Portal lookup.
- The IGST consolidated source used for some sections was last updated 2020; later amendments and the current effective text require review.
- The e-invoicing sources contain a boundary ambiguity at exactly ₹5 crore (notification wording says “exceeds” while official tutorial wording says “and above”). No threshold rule should be automated from this checkpoint.
- CORD v2 is Indonesian and cannot establish Indian tax treatment or India-specific OCR accuracy.

The source-research workflow was stopped before completion: four source-family reviews (GST invoice/records, IGST/place-of-supply, GSTIN/GST Portal, and e-invoicing) were completed and three queued/running reviews were stopped. Income Tax, Companies Act/MCA, and accounting-standards verification therefore remain incomplete; ICAI standards were not researched. **Session jobs are not portable to another account.** Recheck all pending official sources on resume; do not assume the remaining research completed.

## Data excluded intentionally

- Raw CORD images, Parquet shards, local annotation files, and any user/private financial documents are not included.
- No Indian real-document dataset was present. No Indian real-document OCR evaluation has been performed.
- The archive must contain only code, documentation, configuration, and test fixtures. Verify its file manifest before sharing.

## Work not yet completed

1. Finish and independently verify official sources for Income Tax, Companies Act/MCA, notified AS/Ind AS, and ICAI auditing/professional standards; create the versioned source registry and freshness report.
2. Implement the deterministic, source-linked experimental compliance engine, including applicability, effective dates, missing-evidence behavior, and professional-review outcomes. Do not invent rates, thresholds, requirements, or legal interpretations. The current draft schema and arithmetic checks are not a legal compliance engine.
3. Run the requested CORD tax error analysis on the 40 historical final-split tax labels as **diagnostic/exploratory only**; never use that old final set to tune thresholds.
4. Use the CORD development split only for latency experiments; profile stages, compare one optimization at a time against the unmodified control, and freeze the selected configuration before any later fresh holdout.
5. Complete Indian financial-document evaluation planning and document the authorized-data acquisition blocker. A fresh authorized Indian holdout is not available in this workspace.
6. Run targeted inherited OCR/invoice regressions and the full backend suite if the environment permits; report exact tests, skips, failures and warnings.
7. After the remaining India-first source review, compliance-engine work and authorized OCR evaluation, produce the comprehensive final Phase 9E.3 report and aggregates. This task’s separate dataset-audit/analytics checkpoint was produced on 2026-10-15.

## Additional work after the original handoff (2026-10-15)

- An existing-application audit and dataset-suitability report were added. The CORD/Indonesia references were verified as historical or experiment-only; there are no whole-word CORD/Indonesia references or experiment imports in the active `backend/app/` runtime. The only `pyarrow` pin is optional and scoped to the local CORD converter. Preserve the historical CORD reports; do not use them as Indian GST evidence.
- UCI Online Retail II was downloaded from UCI’s official archive to temporary storage, checked against the existing Online Retail workbook, and kept out of the project. A separate analytics experiment evaluated the non-overlapping 2009-12-01 through 2010-11-30 period (502,938 invoice lines) against an independent Decimal baseline; aggregate and all monthly amounts/counts matched. This is not cash-flow, fraud, compliance, or India-specific validation.
- See [`EXISTING_APPLICATION_AUDIT.md`](EXISTING_APPLICATION_AUDIT.md), [`DATASET_SUITABILITY_REPORT.md`](DATASET_SUITABILITY_REPORT.md), and `backend/experiments/uci_online_retail_ii_analytics/`. No production application code or application tests changed. The India-source verification, authorized Indian invoice data, and remaining items below are still open.

## Resume instructions

1. Extract this ZIP into a new, separate workspace; do not overwrite an earlier checkpoint.
2. Read this file and `docs/phase9e3/INITIAL_ASSESSMENT.md` first.
3. Treat changes under `backend/experiments/` as experimental only; do not integrate into production OCR, financial calculations, APIs, authentication or frontend without separate review/testing.
4. Keep any fresh authorized documents and annotations outside the checkout and final archive. Never upload raw documents to external services.
5. Continue with current official-source verification and the remaining Phase 9E.3 tasks above. Record source access dates and uncertainty; do not describe the knowledge base as current in perpetuity.
