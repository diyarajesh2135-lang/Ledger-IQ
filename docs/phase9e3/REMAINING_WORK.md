# LedgerIQ — Remaining Work Checklist

This checklist records work still needed after the 2026-10-15 verification. It is intentionally explicit about unfinished Phase 9E.3 items and evidence limitations.

## Additional work completed on 2026-10-15

- Completed the existing-application and CORD/Indonesia boundary audit; no CORD or Indonesia reference is connected to `backend/app/`, and the CORD `pyarrow` dependency remains isolated and optional.
- Verified UCI Online Retail II availability, CC BY 4.0 source terms, workbook schema/date overlap, and data quality; ran an isolated Decimal-baseline comparison on 502,938 rows, with zero monthly mismatches and exact-to-penny aggregates. See [`DATASET_SUITABILITY_REPORT.md`](DATASET_SUITABILITY_REPORT.md) and [`EXISTING_APPLICATION_AUDIT.md`](EXISTING_APPLICATION_AUDIT.md).
- Kept the experiment out of production: no production service or application test file was changed. The new results establish only invoice-line arithmetic on a UK retail dataset, not cash-flow, fraud, India GST, or OCR performance.

## Application and dependency follow-up

- [ ] Review and resolve the remaining Python dependency advisories in a compatibility-focused update: `starlette 0.41.3` (constrained through FastAPI), `sentence-transformers 3.3.1`, and `transformers 4.57.6`. Re-run the complete backend suite, model-loading tests and dependency audit after any upgrade.
- [ ] Add chunk splitting/code-splitting to reduce the approximately 795.68 kB production JavaScript chunk if desired; current build succeeds but reports the >500 kB advisory.
- [ ] Add frontend unit/component tests and an automated browser smoke suite. Current frontend verification is type checking, production build, and a development-server/API-proxy health probe.
- [ ] Decide whether to add supported database migrations and durable database-backed storage. The current implementation uses filesystem stores; `DATABASE_URL` is not wired to an active database migration layer.
- [ ] Add/document a deployment manifest/container only if a deployment target is selected; this checkpoint contains no usable Dockerfile or Compose deployment.
- [ ] If production OCR is required, perform a controlled local model-load/inference check with authorized documents and record its exact model/runtime setup. The real pretrained OCR test was skipped here.
- [ ] Install the optional `pyarrow` dependency only in a separate experiment environment if rerunning the Phase 9E.2 CORD converter tests; keep CORD data and outputs outside the project tree.

## Production security and operations

- [ ] Before deployment, configure a long random JWT secret, production mode/auth enforcement, exact CORS origins, trusted hosts, HTTPS/TLS, persistent access-controlled storage, backups, and a shared rate limiter appropriate to a multi-instance deployment.
- [ ] Review the remaining Python advisories and their reachability/impact; do not treat the scanner record count as a severity score.
- [ ] Validate organization isolation at the chosen durable repository/database boundary if storage is migrated.
- [ ] Add a server-side session revocation/logout design only if immediate token invalidation is required; the current frontend logout clears its session-storage token and access tokens expire.
- [ ] Decide whether remote LLM-backed answering is required. No LLM provider credentials were configured or tested; retrieval-only behavior remains available and must not fabricate answers.

## Phase 9E.3 India-first research, rules and evaluation

- [ ] Complete independent current official-source reviews for Income Tax, Companies Act/MCA, notified AS/Ind AS and ICAI auditing/professional standards; record jurisdiction, source URL, version/effective date, access date, provenance and freshness review.
- [ ] Build the deterministic experimental compliance engine only after source review. It must model rule version/effective dates/applicability, evidence gaps, uncertain outcomes, review escalation and source links; unknown facts must not become a pass.
- [ ] Keep the engine experimental and separate from production invoice OCR/validation until separately reviewed and tested. No GST rates, thresholds, filing duties or legal conclusions may be inferred from OCR alone.
- [ ] Run the handoff's requested frozen-pipeline CORD tax-label diagnostic only as exploratory analysis on the historical split; do not tune on it or call it independent validation.
- [ ] Perform Phase 9E.2 latency experiments on the development split only, compare one stage/optimization at a time to the unchanged control, and freeze settings before any fresh holdout.
- [ ] Secure authorized Indian invoice/receipt acquisition and a privacy-governed annotation/holdout plan. Keep originals, annotations and identifiers outside the repository and checkpoint. No Indian real-document OCR evaluation is available in this workspace.
- [ ] Do not use Indonesian CORD results as evidence of Indian GST accuracy. Do not treat arithmetic-only checks as legal GST compliance.

## Acceptance evidence before calling the India-first work complete

- [ ] Independent source verification completed and freshness-report generated.
- [ ] Deterministic rules are source-linked, versioned, conservative for missing/ambiguous facts and covered by unit/regression tests.
- [ ] Any OCR accuracy claim uses an authorized, annotated, fresh Indian holdout with a frozen evaluation protocol and reports field-specific uncertainty and review rates.
- [ ] Production changes have separate integration/security review and regression evidence; experimental Phase 9E.3 code remains isolated until then.
