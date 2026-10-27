# Phase 9E.3 — Remaining Work and Stop-State Handoff

**Status date:** 2026-10-15  
**Base checkpoint:** `AI_CA_Project_PHASE9E3_PROGRESS_CHECKPOINT_2026-10-15.zip`  
**Purpose:** Resume guide for a separate AI tool after overlaying the incremental extra-files ZIP.  
**Production scope:** No production OCR, financial calculation, API, authentication, or frontend behavior was changed.

## What was added after the base checkpoint

- A CORD-only, aggregate-output tax diagnostic module and synthetic tests. The diagnostic deliberately uses the existing frozen OCR/extraction arms and does not import the Indian money parser.
- Official-source findings for additional India regulatory/accounting sources, saved in `research/india_additional_sources_verified_2026-10-15.json`.
- This handoff document and a delta-package README.

The base checkpoint already contains the Indian monetary parser, arithmetic-only invoice checks, draft India invoice schema, local annotation validator and acquisition/annotation guide, source-registry validation/freshness utility, experimental stage-timing instrumentation, and related tests. Preserve those files and older checkpoints.

## Work status by requirement area

### Part 3 — CORD tax-field diagnosis

- **Code status:** Diagnostic implementation and synthetic tests are included in the delta ZIP.
- **Run status:** A diagnostic run against the 40 annotated CORD final-split tax documents was started and then stopped at the user's request. No aggregate report was saved. **There are no new measured tax-diagnostic results in this handoff.**
- **Next:** Review the diagnostic, especially denominator handling for any invalid reference values; validate the external dataset; run once only if authorized. Do not tune thresholds or claim independent validation from this already-used CORD final split. Keep any raw CORD images, labels, OCR text, IDs, paths, and per-document outputs outside the checkpoint.

### Part 4 — OCR latency

- Experimental timing hooks were added in the base checkpoint, but a complete measured cold-start/warm-run breakdown across decode, each transform, initialization, inference, extraction, validation and serialization is not completed here.
- No latency optimization has been selected or measured to a final standard. Preserve the existing adaptive implementation as the control; do not describe a speedup or accuracy trade-off without new measurements.

### Part 5 — India-specific OCR evaluation

- The base checkpoint contains an India-focused acquisition/annotation guide, schema and local validator.
- No authorized, annotated Indian invoices/receipts were available in this work, and no real Indian-document OCR evaluation has been performed. CORD is an Indonesian receipt dataset and is not an India accuracy substitute.
- Acquire documents only with authorization, keep raw files local, create a development/held-out split, freeze settings, and evaluate separately before making India accuracy claims.

### Parts 6–7 — Legal reference and deterministic compliance engine

- The base checkpoint contains a **registry validation/freshness helper**, not a populated, versioned compliance registry.
- The delta includes additional official-source research notes, with effective-date and currentness caveats. These notes do not constitute a complete legal review.
- **No deterministic Indian compliance rules engine was implemented.** GST invoice rules, place of supply, e-invoicing applicability, Companies Act/Rules, Income-tax record rules, accounting standards and ICAI standards must not be presented as automated compliance checks based only on this research packet.
- Next: build the registry schema/data using source IDs and provision references; verify amendments and effective periods against current official material; add source-linked rule logic with explicit applicability, missing-data abstention, traceable evidence references and tests. Never calculate a final tax liability or certify compliance from OCR alone.

### Part 8 — Applicability

- The base checkpoint includes a draft India invoice schema with unknown-by-default applicability/provenance concepts.
- Entity- and transaction-specific applicability is not fully implemented. Do not apply every GST, tax-audit, Companies Act or accounting-standard rule universally.

### Part 9 — Indian financial formats

- The base checkpoint contains an experimental Indian monetary parser and deterministic arithmetic-only checks with synthetic/unit tests. These are code-level checks, not real-document OCR accuracy or legal findings.
- Preserve the distinction between a mathematically plausible total and legally correct GST treatment.

### Part 10 — Freshness

- The base checkpoint contains a source freshness validator with a project review-age policy. That policy is a review signal, **not a statutory deadline**.
- No populated rule registry or recurring review workflow is delivered in this delta. A future engine must abstain or request qualified review when a source/rule is stale, ambiguous or out of scope.

## Official-source research caveats

- GST research files in the base checkpoint distinguish official syntax guidance from authoritative active-status lookup and document unresolved e-invoice threshold boundaries. Do not infer GSTIN registration/status from syntax alone.
- The additional Income-tax research covers the Income-tax Act 2025 section 62, Income-tax Rules 2026 rule 46, and transition guidance, but it does not resolve every taxpayer/profession/presumptive-tax fact pattern.
- Companies Act section 128 and Rule 3 material was checked from Government-hosted sources, but current consolidated rule status was not exhaustively reconciled. The 2015 Ind AS compilation and Accounting Standards materials are not a complete current applicability determination. ICAI's standards catalogue is reference-only; audit applicability remains engagement-specific.
- The additional JSON records verification dates, source revisions, scope and caveats. Recheck primary sources before production use. Do not treat a source being official as proof that every rule is current or applicable to a particular taxpayer.

## Final deliverables still outstanding

- Complete, reviewed CORD diagnostic report (only if authorized to run; diagnostic, not confirmatory).
- Full latency instrumentation results and controlled optimization comparison.
- Authorized Indian-document evaluation results or a documented acquisition blocker.
- Populated/versioned India source registry and tested deterministic compliance-engine prototype.
- Final Phase 9E.3 technical report, integrated separate checkpoint ZIP, privacy scan, integrity check and checksums.

No raw sensitive documents were added to the project or delta package. The CORD diagnostic job was stopped before producing result files. Do not claim the Phase 9E.3 task is complete or production-ready based on this handoff.
