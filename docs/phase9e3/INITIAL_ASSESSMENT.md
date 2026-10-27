# Phase 9E.3 — Initial Project Assessment

**Assessment date:** 2026-10-15  
**Source checkpoint:** `AI_CA_Project_PHASE9E2_CORD_REAL_RECEIPT_CHECKPOINT.zip`  
**Source checkpoint SHA-256:** `1df07b94d2c63cdbf5c3a8b595e41832e95567d59aab43c816a6d17d9a01ead6`  
**Working copy:** `AI_CA_Project_PHASE9E3` (separate from the source checkpoint)

## Current capabilities

- Production invoice OCR is handled by `InvoiceOCRService` and deterministic `invoice_preprocessing_service`; production extraction and validation are separate services.
- The Phase 9D experimental package contains image-quality signals, quality-triggered adaptive preprocessing, a field-candidate ranker, and synthetic benchmark code.
- Phase 9E.1 adds a local-only image/PDF annotation validator and a paired benchmark runner. The frozen settings live in `backend/experiments/ocr_phase9e1/frozen_config.json`.
- Phase 9E.2 adds a pinned CORD v2 conversion path and reports a completed 100-document Indonesian receipt benchmark. Its final split has 40 annotated tax values; all three evaluated arms achieved 0/40 tax exact matches. CORD provides no invoice-number or date annotations. These are historical CORD results, not Indian-invoice accuracy.
- The application includes audit assistance (`audit_service`), human review models, and RAG retrieval/answer generation. These support evidence-backed review and policy retrieval; they are not a deterministic, versioned legal-compliance rules engine.

## Material gaps and risks

1. **Tax extraction:** existing experiments target English labels and financial formats. The CORD tax failures need a frozen-pipeline diagnostic to separate OCR visibility, label/amount association, parser coverage, and review-gate behavior; those results must not be used to tune on CORD's already-used final split.
2. **Runtime:** Phase 9E.2 reports mean latency of 16.29 s for production preprocessing versus 27.87 s for adaptive preprocessing per document on its 100-document CPU-only CORD run, with no failed arms. The historical comparison shows an accuracy/latency trade-off on that dataset, not general superiority. The runner does not yet break the whole path into all requested decode, quality, individual transform, OCR, extraction, validation, and serialization stages.
3. **Indian financial formats:** production invoice amounts are stored as floating-point values, the production arithmetic tolerance is a broad fixed ₹1, and the current GSTIN recognizer is a shape-pattern match. Neither should be treated as full locale-aware financial parsing or authoritative GSTIN validation.
4. **Rule applicability and provenance:** repository search found no dedicated GST/compliance rule package or official source/version registry. Existing invoice checks are generic arithmetic/completeness checks; audit findings and RAG evidence do not establish statutory applicability. No tax rates, thresholds, filing obligations, or invoice exceptions should be inferred from OCR alone.
5. **India data:** the reviewed checkpoint contains no Indian invoice/receipt benchmark. CORD is Indonesian and cannot calibrate Indian scripts, GST labels, document conventions, or Indian monetary-field accuracy. Any India-specific accuracy claim needs separately authorized, privacy-governed, annotated Indian documents and a held-out design.

## Phase 9E.3 boundaries and plan

- Keep all changes under the Phase 9E.3 experimental/docs/tests areas; leave production OCR, APIs, UI, storage, audit, and RAG behavior unchanged.
- Use the inherited frozen pipeline as the control. Separate historical CORD test diagnostics from any development-only profiling or optimization experiments; never tune on the already-used CORD test set and call it independent validation.
- Keep CORD source data, derived images, raw OCR/reference text, values, document IDs, private paths, and per-document diagnostics outside the project/checkpoint. Include only reviewed, redacted aggregates.
- Build Indian-format test fixtures for software verification, not accuracy claims. A compliance prototype should be deterministic, rule-versioned, source-linked, conservative about unknown applicability, and explicitly non-legal-advice; human review is the default when facts or source coverage are incomplete.
- Research and record current official Indian sources before encoding any legal rule. Do not invent tax rates, statutory dates, thresholds, or filing duties.

**Change status at assessment:** no source code has been modified. This assessment is the first Phase 9E.3 project addition and precedes implementation.
