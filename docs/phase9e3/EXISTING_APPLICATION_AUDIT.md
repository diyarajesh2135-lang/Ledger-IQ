# LedgerIQ existing-application audit

## Application status

The checkpoint contains the existing React 19, TypeScript, Vite and Tailwind client, plus a FastAPI/Python backend. The backend exposes 39 OpenAPI paths across eight route modules and contains 34 service modules. Storage is filesystem-backed. There are no database migrations or database-backed persistence in the active application. The frontend has routes and API calls for the workspace, datasets, analysis, Co-Pilot, invoices, audit, reports, security, and authentication. Presence of a route or service confirms implementation in code, not production accuracy or completeness.

The prior checkpoint verification ran `pnpm check`, `pnpm build`, dependency audits, backend startup/OpenAPI/health checks, controlled API workflows, and the full backend test suite. The recorded backend result was **264 passed, 2 skipped, 0 failed**. The skipped checks were opt-in real PaddleOCR inference and the optional CORD Parquet converter test requiring `pyarrow`. See [the checkpoint verification report](VERIFICATION_REPORT.md) for commands and limitations.

## Capability and evidence map

| Capability | Current implementation | Evidence and remaining boundary |
|---|---|---|
| Upload and preprocessing | Dataset upload, normalization, and filesystem storage in the FastAPI dataset routes/services. | The controlled end-to-end upload used the checkpoint’s synthetic regression CSV. It verifies software flow, not financial accuracy on live SME books. No database migrations or durable production store are present. |
| Transaction classification | Classification API/service exists in `backend/app/services/classification.py`. | No verified external supervised benchmark has been run. The separate IEEE-CIS experiment has models and split/metric code, but no Kaggle training files were present; its tests use small schema fixtures only. |
| Anomaly detection | Production statistical and Isolation Forest paths exist in `backend/app/services/anomaly_detection.py` and related service code. | No verified fraud labels are available for UCI Online Retail. Experimental FCAS is isolated under `backend/experiments/` and is a review-prioritization score, not a fraud probability. Phase 9B.1 reports ranking, score stability, and synthetic perturbation recovery only; its own report disclaims real fraud-performance claims. |
| Financial analytics | `backend/app/services/analytics.py` computes positive/negative totals, net, average, monthly trends, and category aggregates. | Previously exercised end-to-end with a synthetic fixture. This task adds a separate real-data arithmetic check; see the experiment report. Even a numerical match on retail invoice lines does not establish the correctness of banking cash-flow semantics. |
| Risk and recommendations | Deterministic indicators and recommendation services exist in `backend/app/services/risk_assessment.py` and `backend/app/services/recommendations.py`. | No independently adjudicated outcome labels, calibrated risk probabilities, or external decision-quality validation are present. |
| Explainability and RAG | Explanation/reporting paths and document retrieval/embedding services exist. | Unit and route tests passed with fixtures. Live external LLM quality, retrieval grounding, and explanation faithfulness were not established in the checkpoint verification. |
| Invoice OCR and extraction | Production PaddleOCR and extraction/preprocessing services exist under `backend/app/services/`. | No Indian GST invoice image corpus or Indian field-accuracy results are in the checkpoint. The prior real OCR evaluation is on Indonesian receipts and must not be used as Indian OCR evidence. |
| Invoice reconciliation and duplicates | Reconciliation and duplicate-candidate services exist under `backend/app/services/invoice_reconciliation_service.py` and `backend/app/services/invoice_duplicate_service.py`. | Existing tests exercise software behavior on fixtures; there is no external adjudicated invoice/transaction benchmark or proof that similarity candidates are actual duplicates. |
| Audit assistance | Audit-finding and report services exist in `backend/app/services/audit_service.py`. | No independently adjudicated audit-finding corpus or legal-compliance certification is present. Arithmetic checks do not establish GST compliance. |

## Existing real-data and experiment evidence

- **UCI Online Retail, dataset 352:** Phase 9A records an inspected workbook with 541,909 rows and eight fields. It reported missing customer IDs, duplicate lines, cancellation-prefixed invoices, negative quantities, and zero-price rows. Phase 9B.1 ran a chronological 60/40 comparison of FCAS, train-fitted statistical rules, and Isolation Forest. The results quantify score distributions, review volumes, score stability, and a deliberately synthetic amount perturbation. They do **not** measure real fraud accuracy because the source has no verified fraud labels. See the [Phase 9A report](../phase9a/PHASE9A_TECHNICAL_REPORT.md) and [Phase 9B.1 report](../phase9b1/PHASE9B1_TECHNICAL_REPORT.md).
- **IEEE-CIS:** The supervised pipeline and manifest exist under `backend/experiments/fraud_supervised/`, but no real competition files or real-data results are present. Its fixture tests validate code contracts only. See the [Phase 9C report](../phase9c/PHASE9C_TECHNICAL_REPORT.md).
- **CORD v2:** Phase 9E.2 did run on 100 real Indonesian receipts. On that specific test split, adaptive preprocessing reduced CER from 43.06% to 26.74% while mean latency rose from 16.29 s to 27.87 s. All arms had 0/40 exact tax-field matches. The run had a documented protocol deviation and is exploratory, not confirmatory. It is not Indian GST evaluation. See the [Phase 9E.2 results](../phase9e2/PHASE9E2_RESULTS_REPORT.md) and [technical report](../phase9e2/PHASE9E2_TECHNICAL_REPORT.md).
- **SROIE and Indian invoice images:** No source files were acquired or evaluated. The Phase 9E.3 annotation schema and acquisition instructions are plans and validation tooling, not accuracy results.
- **Synthetic transaction fixture:** `backend/data/sample/` supports regression tests and controlled workflow checks only; it is not evidence of real business performance.

## CORD v2 and Indonesian OCR boundary

A whole-word search found **no CORD, Indonesian, or Indonesia reference in `backend/app/`** and no active application import of `backend/experiments/ocr_phase9*`. Production OCR is not wired to the CORD converter or to Indonesian-specific evaluation.

The preserved historical/isolated CORD material is located in:

- `backend/experiments/ocr_phase9e2/convert_cord_v2.py` and `backend/experiments/manifests/cord_v2_phase9e2_manifest.json` — converter and source manifest.
- `backend/experiments/manifests/phase9e2_preregistration.json` and `docs/phase9e2/PHASE9E2_PROTOCOL.md` — historical protocol.
- `backend/experiments/ocr_phase9e3/cord_tax_diagnostic.py` — explicitly diagnostic-only reuse of the historical final split. Its report schema sets `indian_document_evaluation` to false and labels the split historical; it is not an active production evaluation.
- `backend/tests/experiments/test_ocr_phase9e2.py` and `backend/tests/experiments/test_ocr_phase9e3_cord_tax_diagnostic.py` — converter/diagnostic software tests, not a production OCR benchmark run.
- `backend/experiments/ocr_phase9e2/requirements.txt` — optional `pyarrow` pin for the local Parquet converter. `pyarrow` is absent from the base `backend/requirements.txt`.
- `docs/phase9e2/` and `docs/phase9e3/SESSION_HANDOFF.md` — historical results, source, limitations, and future work.

No removal was warranted: the CORD code is not an active application dependency, and the Parquet package is isolated and optional. Historical results and reproducibility records were preserved. Future OCR evaluation should use a separately authorized Indian invoice corpus and GST-field annotation protocol; CORD, SROIE, or generic PaddleOCR capability cannot establish Indian GST performance.

## Main gaps to address later

The next core-finance priority is evidence on representative SME ledger and company data with transparent labels or independently checkable calculation baselines. Fraud, risk, recommendation, and audit claims need adjudicated outcomes and time/entity-aware validation. Indian company-level financial analysis needs authorized MCA exports, a documented license/terms review, and a concept/schema crosswalk. The separate Indian invoice-OCR workstream still needs an authorized, privacy-reviewed image corpus and fresh holdout. The checkpoint’s [remaining-work checklist](REMAINING_WORK.md) lists deployment/security and research follow-ups.
