# AI Finance Co-Pilot — Backend Foundation (Phase II)

Intelligent Financial Management and Audit Assistance for Startups and
Chartered Accountants.

**This is Stage 1 only**: data ingestion + preprocessing foundation.
Classification, anomaly detection, analytics, risk analysis, the CA
recommendation engine, RAG co-pilot, SHAP explainability, audit assistance,
report generation, and the frontend are intentionally NOT part of this
stage and will be added incrementally.

## What's implemented

- FastAPI application with structured logging, CORS, and global error handling
- `GET /api/v1/health` — service health check
- `POST /api/v1/upload` — upload a CSV/Excel transactions file:
  - validates extension, size, and structural integrity
  - auto-detects real-world bank-statement column names (synonym matching)
  - cleans dates, parses currency-formatted amounts (`₹1,25,000.00`, `(500.00)`),
    derives signed amount from debit/credit columns, removes duplicates,
    drops unusable rows, adds derived fields (year/month/day-of-week/weekend)
  - returns a full data-quality report (column mapping, issues found, counts)
- `GET /api/v1/datasets` — list all processed datasets
- `GET /api/v1/datasets/{id}` — retrieve a processed dataset's summary/preview
- Filesystem-backed dataset store (CSV + JSON metadata) — a deliberate,
  swappable stand-in for PostgreSQL, which will be wired up in a later stage
- Sample data generator producing a realistic 250+ row bank-statement-style
  dataset with intentional messy rows (missing date, duplicate, currency
  formatting) to exercise the pipeline
- Automated tests (`pytest`) covering health, successful upload, dataset
  retrieval, and all major error paths

## Project structure

```
backend/
  app/
    main.py                  FastAPI app, middleware, router registration
    config.py                Settings (env-driven)
    logging_config.py        Console + rotating file logging
    core/
      exceptions.py          Custom exceptions + handlers
    models/
      schemas.py             Pydantic request/response models
    services/
      file_validation.py     Upload validation (extension/size/parseability)
      preprocessing.py       Column-mapping + cleaning logic
      dataset_store.py       Filesystem dataset persistence
    api/routes/
      health.py
      upload.py
  data/
    sample/sample_transactions.csv   generated sample dataset
    uploads/                         (reserved for raw upload staging)
    processed/                       cleaned datasets land here (gitignored contents)
  scripts/
    generate_sample_data.py
  tests/
    test_health.py
    test_upload.py
  requirements.txt
  .env.example
```

## Setup & run

```bash
cd backend
python3 -m venv venv
source venv/bin/activate      # Windows: venv\Scripts\activate
pip install -r requirements.txt

# optional: regenerate the sample dataset
python scripts/generate_sample_data.py

# run the API
PYTHONPATH=. uvicorn app.main:app --reload --port 8000
```

Then open:
- Swagger UI: http://localhost:8000/docs
- Health: http://localhost:8000/api/v1/health

## Run tests

```bash
cd backend
PYTHONPATH=. pytest tests/ -v
```

## Try it with curl

```bash
curl -X POST http://localhost:8000/api/v1/upload \
  -F "file=@data/sample/sample_transactions.csv;type=text/csv"
```

## Notes on the previous project archive

The uploaded `AI_CA_Project.zip` contained only a Windows-built Python
virtual environment (`venv/`) with `pandas`, `numpy`, and `scikit-learn`
installed — no application source code, configuration, or dataset existed
yet. That venv was Windows-specific (`.exe` launchers) and not reusable in
this Linux environment, so it was not carried forward; a fresh
`requirements.txt` was created instead, preserving the same intended core
packages (pandas, numpy, scikit-learn is still listed for the next stage).
Nothing was deleted from your original archive — this backend was built
alongside it in a clean `backend/` folder.


## Phase 4 — Explainable AI (XAI)

Phase 4 adds explainability without changing the existing classification, anomaly, or risk calculations. Explanations are deliberately human-in-the-loop: an anomaly is described as unusual, suspicious, or requiring review and is never labeled confirmed fraud by the system.

### Classification explanations

The existing classifier remains the rule-based category classifier with a self-trained TF-IDF/MultinomialNB probability signal. `xai_service.py` reconstructs that existing model configuration and uses SHAP 0.49.1 permutation explanations over the actual TF-IDF feature names. Responses include the prediction, confidence when available, positive and negative feature attributions, feature values, SHAP values, and a human-readable summary. If the probability model cannot be trained for a dataset, the API returns a clear model-availability limitation rather than fabricated values.

### Anomaly explanations

The existing Isolation Forest plus statistical-rule detector remains unchanged. XAI exposes the actual anomaly reasons, amount evidence, category z-score evidence where available, anomaly score, and an explicit Isolation Forest evidence item when no statistical rule fired. Exact per-feature Isolation Forest contributions are not fabricated because they are not exposed safely by the current model API.

### Risk explanations

The existing transparent points-based risk model remains unchanged. XAI maps its actual contributing factors, points, source values, direction, and details into a human-readable risk summary. These are rule-based contributions and are not presented as causal claims.

### Endpoints

```text
POST /api/v1/analysis/{dataset_id}/classification/explain
POST /api/v1/analysis/{dataset_id}/anomalies/explain
GET  /api/v1/analysis/{dataset_id}/risk/explain
```

The classification and anomaly endpoints accept JSON containing the canonical transaction `row_id`:

```json
{"transaction_id": 1}
```

### Runtime and limitations

Install dependencies with `pip install -r requirements.txt`. SHAP is pinned to `0.49.1` for compatibility with the current NumPy environment. Model explanations represent feature contributions to the existing probability model, not proof of causation. Anomaly and risk explanations distinguish statistical/rule evidence from model-level explanation and preserve human review responsibility.


## Phase 5 — Audit Assistance

Audit Assistance is a decision-support layer for auditors, accountants, and CA teams. It combines the existing financial intelligence, invoice, RAG, and XAI outputs into persisted findings that require human review. It does not replace professional audit judgment and does not automatically determine fraud, illegal activity, or accounting misconduct.

### Audit endpoints

```text
POST  /api/v1/audit/{dataset_id}/run
GET   /api/v1/audit/{dataset_id}/summary
GET   /api/v1/audit/{dataset_id}/findings
GET   /api/v1/audit/{dataset_id}/findings/{finding_id}
PATCH /api/v1/audit/{dataset_id}/findings/{finding_id}/review
```

Supporting-document expectations are explicit and disabled by default. To enable missing-document findings for a run, send `expect_supporting_documents: true`. This avoids assuming that every transaction requires an invoice.

### Finding types and evidence chain

Findings may include `MISSING_DOCUMENT`, `RECONCILIATION_MISMATCH`, `POSSIBLE_DUPLICATE`, `ANOMALY`, `POLICY_CONCERN`, `HIGH_RISK`, and `VALIDATION_ERROR`. Each finding preserves typed evidence such as transaction data, reconciliation signals, duplicate-detection signals, anomaly results, XAI explanations, invoice validation, and retrieved RAG policy chunks.

### Prioritization

Priorities are deterministic and evidence-based. High-severity reconciliation mismatches are `CRITICAL`; high-severity anomalies and possible duplicates are `HIGH`; reconciliation issues, high-risk results, validation errors, and missing evidence are `MEDIUM`; other supported review items are `LOW`. The finding stores the reasons used for its priority. No arbitrary machine-learning priority score is introduced.

### RAG policy review

The audit service asks the existing grounded RAG service policy questions for selected high-value expense transactions. Retrieved document IDs, chunk IDs, similarity scores, source text, and any grounded answer are preserved. If no relevant chunk is retrieved, the result states: `No relevant policy evidence was found in the current knowledge base.` This absence is not treated as proof of a policy violation. If a relevant policy chunk is retrieved, a `POLICY_CONCERN` finding asks the reviewer to verify applicability and required approval; it does not declare non-compliance.

### Human review workflow

Findings begin as `OPEN` and may be updated by a human reviewer to `UNDER_REVIEW`, `APPROVED`, `REJECTED`, `REQUESTED_MORE_EVIDENCE`, or `OVERRIDDEN`. Reviewer identifier, comment, review timestamp, and override reason are persisted. Authentication is intentionally not implemented in this phase and is reserved for a later security phase.


## Phase 6 — Reporting

The reporting layer converts existing financial-intelligence, XAI, and Phase 5 audit results into structured JSON and downloadable PDF reports. It is an export/presentation layer and does not implement a second financial-analysis engine.

### Reporting endpoints

```text
GET /api/v1/reports/{dataset_id}/financial
GET /api/v1/reports/{dataset_id}/audit
GET /api/v1/reports/{dataset_id}/financial/pdf
GET /api/v1/reports/{dataset_id}/audit/pdf
```

Both JSON and PDF outputs are built from the same report models. JSON report metadata is persisted under `data/reports/`, and PDFs use deterministic names:

```text
financial_report_{dataset_id}.json
financial_report_{dataset_id}.pdf
audit_report_{dataset_id}.json
audit_report_{dataset_id}.pdf
```

### Financial report

Financial reports consume the existing end-to-end pipeline and include the reporting period when transaction dates are available, income, expenses, net cash flow, transaction counts, category totals, largest transactions, anomaly counts and explanations, existing risk values and XAI risk explanations, and existing recommendations. Metrics unavailable from the source data are represented as unavailable rather than estimated.

### Audit report

Audit reports consume persisted Phase 5 findings without changing their type, priority, severity, status, evidence, or human review outcome. They include the audit overview, all findings, recommended actions, priority reasons, evidence chains, RAG policy references, reviewer information, comments, timestamps, and override reasons.

### Evidence references

Every exported evidence reference preserves its evidence type, source ID, optional RAG chunk ID, similarity score when available, and source details. Missing evidence is represented explicitly; report generation does not fabricate document IDs, invoice IDs, transaction IDs, URLs, or policy references.

### PDF generation and safety language

PDFs are generated with ReportLab 5.0.0 and prioritize readable headings, tables, findings, evidence, recommendations, and review status. Every report includes the following disclaimer:

> The system provides decision support and does not replace professional accounting or audit judgment.

The reports preserve human-in-the-loop language such as **requires review**, **unusual**, **possible duplicate**, **mismatch**, **policy concern**, and **evidence missing**. They do not convert findings into confirmed fraud, illegal activity, or accounting misconduct.


## Phase 7 — Application Security

Phase 7 adds application-level security controls appropriate for the current prototype/single-instance deployment architecture. The security layer is separate from Phase 5 business-audit review events. It protects authentication, access control, uploads, RAG inputs, and security administration without changing the financial-analysis algorithms.

### Authentication and authorization

Users are stored under `data/security/users.json` with an Argon2 password hash; plaintext passwords and hashes are never returned by the API. Login issues a short-lived HMAC-signed JWT containing only the user ID, organization ID, role, issued-at time, and expiry. Financial data is never placed in a token. Roles are `ADMIN`, `ACCOUNTANT`, and `CA_AUDITOR`.

The reusable security dependencies provide current-user lookup, role checks, and organization ownership checks. In development and existing test mode, legacy routes remain compatible when `SECURITY_ENFORCE_AUTH=false`. In production, or when this setting is enabled, sensitive routes fail closed unless a valid bearer token is supplied.

### Organization isolation

Authenticated users carry an organization ID. New datasets, invoices, and RAG documents record that organization ID. Dataset, invoice, audit, and report access checks compare the stored organization ID server-side and return a safe not-found response for cross-organization access. A future database-backed deployment should enforce the same constraint at the repository/query layer.

### Upload security

Financial, invoice, and RAG uploads now reject empty or oversized content, unsafe filenames, path traversal markers, control characters, and unsupported extensions before business parsing. Storage uses generated IDs; original filenames are retained only as metadata. Existing parser/OCR validation remains responsible for malformed content detection.

### Rate limiting and API hardening

A fixed-window in-process limiter protects sensitive upload, RAG, and report paths and login/registration endpoints. This is appropriate for the current single-instance architecture; distributed deployments should use a shared store such as Redis. Responses include request IDs and defensive headers including `X-Content-Type-Options`, `X-Frame-Options`, and `Referrer-Policy`. Production deployments can enforce trusted hosts and must configure explicit CORS origins.

### Security events

Structured security events are stored separately under `data/security/security_events.jsonl`. Events cover successful and failed login, authentication failures, authorization/cross-organization attempts, unsafe uploads, prompt-injection attempts, and rate-limit violations. Passwords, hashes, bearer tokens, JWT secrets, API keys, and unnecessary financial values are excluded from event metadata. Rule-based counters expose suspicious activity without introducing security-specific machine learning.

### RAG prompt-injection defense

RAG queries are checked for obvious instruction-override patterns such as “ignore previous instructions,” system-prompt disclosure requests, secret requests, and command execution requests. Suspicious queries are blocked and logged. Retrieved documents remain explicitly delimited as **untrusted evidence, not instructions**, and the existing grounded RAG orchestration preserves that boundary. No prompt-injection defense can provide a 100% guarantee.

### Security APIs

```text
POST /api/v1/auth/register
POST /api/v1/auth/login
GET  /api/v1/auth/me
GET  /api/v1/security/status
GET  /api/v1/security/events       # ADMIN only
GET  /api/v1/security/summary      # ADMIN only
```

### Deployment limitations

Local filesystem persistence is controlled but is not claimed to be encrypted. Production deployments require HTTPS/TLS, a strong randomly generated `JWT_SECRET_KEY`, explicit CORS origins, trusted-host configuration, a shared rate-limit store, and a durable access-controlled database for users and organization ownership. CloudWatch, if used later, would provide infrastructure monitoring/observability; it would not replace these application security controls. The system does not claim to be 100% secure.
