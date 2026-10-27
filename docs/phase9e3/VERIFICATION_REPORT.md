# LedgerIQ — Application Verification Report

**Verification date:** 2026-10-15  
**Checkpoint:** Phase 9E.3 merged checkpoint  
**Result:** Application source is present; frontend type-check/build and backend startup/regression checks pass after focused fixes. This is not a production-readiness, legal-compliance, or India-OCR-accuracy certification.

## 1. Project structure and inventory

The extracted project root is `AI_CA_Project_PHASE9E3/`:

```text
client/src/                 React 19 + TypeScript client, routes, contexts, API client, UI components
backend/app/                FastAPI entry point, 8 route modules, 34 services, schemas and security dependencies
backend/tests/              32 test modules, including Phase 9D–9E.3 experiments
backend/experiments/        FCAS, supervised fraud and isolated OCR experiments for Phases 9D–9E.3
backend/data/security/      Sanitized historical security-event fixture
backend/data/sample/        Synthetic bank-statement fixture generated for this verification
backend/scripts/            Sample-data and maintenance scripts
docs/                       Phase 9A onward research, protocols, results and handoffs
```

The client route table includes workspace, authentication/registration, datasets/detail, analysis, Co-Pilot, invoices, audit, reports, security and not-found routes. Its API client declares corresponding `/api/v1` calls. Feature pages and API integrations exist, but only the specific workflows listed below were exercised end to end in this verification.

The backend exposes 39 OpenAPI paths and contains dedicated services/routes for dataset upload, financial analysis, classification, anomaly detection, risk/recommendations, RAG, invoices, audit, reports, authentication and security. Persistence is currently filesystem-backed. No application database migrations, Dockerfile, or Compose deployment configuration were found; `DATABASE_URL` is a placeholder and no database-backed storage was exercised.

## 2. Frontend verification

**Environment:** Node.js 22.13.0, pnpm 11.25.0, locked dependencies.

Commands and results:

```text
pnpm install --frozen-lockfile   PASS
pnpm check                       PASS (tsc --noEmit)
pnpm build                       PASS (Vite 6.4.4)
pnpm audit --prod                PASS — No known vulnerabilities found
```

The production build emitted `dist/public/index.html`, CSS, and JS. The generated JavaScript bundle is approximately 795.68 kB before gzip (206.91 kB gzip); Vite emits its >500 kB chunk advisory. No ESLint or frontend unit-test script is defined in `package.json`, so those checks were unavailable rather than passed.

A direct Vite-to-FastAPI development proxy check served the frontend HTML and returned the backend health JSON through `/api/v1/health`. An initial connection-refused response occurred while the two processes were starting; the retry then succeeded.

## 3. Backend verification and startup

**Environment:** Python 3.12.3; isolated `backend/.venv`; all declared requirements installed. `pdf2image==1.17.0` was added because both production and experimental PDF preprocessing import it. Poppler was available in the environment.

- Parsed **134 Python files** with `ast.parse`: zero syntax errors.
- Root shell scripts passed `bash -n`.
- Started the intended app with `PYTHONPATH=. uvicorn app.main:app`; application startup completed.
- `GET /api/v1/health`: **200**, `status=ok`.
- `GET /docs`: **200**.
- `GET /openapi.json`: **200**, 39 paths.
- No database initialization or migration ran; the project uses local filesystem stores at this stage.

Final backend regression command:

```bash
cd backend
PADDLE_PDX_ENABLE_MKLDNN_BYDEFAULT=False PYTHONPATH=. .venv/bin/pytest -q
```

**Final result: 264 passed, 2 skipped, 0 failed** (266 collected outcomes), with **2 deprecation warnings** (Starlette/AnyIO `BlockingPortal` alias and FAISS importing a deprecated NumPy internal namespace).

The two skips were intentional/conditional: (1) pretrained real PaddleOCR integration requires `RUN_REAL_OCR_TESTS=1` and was not run, and (2) the optional Phase 9E.2 Parquet/CORD converter module requires `pyarrow`, which is not a base backend dependency. The suite does not evaluate Indian-document accuracy.

## 4. Integration workflows actually exercised

A controlled TestClient run used temporary filesystem locations, an ephemeral verification-only JWT secret, and only the generated synthetic transaction CSV:

| Workflow | Evidence/result |
|---|---|
| Health | 200 |
| Registration | 201 |
| Valid login and `/auth/me` | 200; authenticated identity returned |
| Invalid password | 401 |
| Missing/invalid token on protected security endpoint | 401 |
| Synthetic CSV upload | 201; 253 input rows, 252 cleaned rows, one duplicate removed |
| Dataset retrieval | 200 |
| Full financial analysis | 200; classification, anomaly detection, analytics, risk assessment and recommendations returned |
| Frontend-to-backend API proxy | Vite served the client and proxied `/api/v1/health` successfully |

The full backend suite also passed the existing route/service tests for invoice handling, audit finding/review, report JSON/PDF generation, RAG ingestion/retrieval and security. Those tests include test doubles/fixtures; they do not amount to a live external-LLM run or production PaddleOCR evaluation. A backend logout endpoint is not implemented; frontend logout clears the session-storage token locally.

## 5. Security and dependency checks

Security tests exercised Argon2-backed registration/login, invalid/expired tokens, admin-only security endpoints, organization isolation for dataset access, upload traversal/empty/oversize rejection, rate limiting, prompt-injection blocking and safe security-event fields. A separate run with `SECURITY_ENFORCE_AUTH=true` verified that valid credentials unlock protected access and invalid/missing tokens fail closed. The default CORS policy was narrowed to the two local Vite origins and a regression test confirms an arbitrary origin receives no `Access-Control-Allow-Origin` header.

Dependency checks found and fixed these issues:

- `pnpm-workspace.yaml` contained the literal placeholder `esbuild: set this to true or false`; pnpm refused installs/checks because the esbuild postinstall was ignored. It now explicitly permits **esbuild only**. No broad build-script permission was enabled.
- Vite 6.0.7 had 14 reported advisories (including 2 high); Vite was updated within major version 6 to 6.4.4, resolving the Node audit findings. The final production dependency audit reported no known vulnerabilities.
- Updated Python pins using audit-reported fixed versions: PyJWT 2.10.1 → 2.15.0, pypdf 5.1.0 → 6.19.0, python-multipart 0.0.20 → 0.0.31, pytest 8.3.4 → 9.0.3. Full regression tests passed after the updates.
- The final `pip-audit` still reports **24 advisory records across 3 packages**: `sentence-transformers 3.3.1` (1), `starlette 0.41.3` (14), and `transformers 4.57.6` (9). The Starlette pin is constrained by the pinned FastAPI version; the sentence-transformers/Transformers pair is a compatibility-sensitive ML stack. They were not force-upgraded without a dedicated compatibility review. `pip-audit` output did not provide severity ratings for these records.

Production still requires a strong `JWT_SECRET_KEY`, `ENVIRONMENT=production` or `SECURITY_ENFORCE_AUTH=true`, explicit deployment CORS origins, HTTPS, trusted-host settings, and durable access-controlled storage. The default storage is local filesystem and is not claimed to be encrypted or production-secure.

## 6. Defects found and fixes

| Priority | Defect and impact | Resolution/status |
|---|---|---|
| P1 | Outdated Vite dependency produced high-severity dev-tool advisories; workspace build-script policy was an unfinished placeholder and broke pnpm checks. | Updated Vite/lockfile to 6.4.4; allowed esbuild only; removed an obsolete `@ts-expect-error` exposed by the updated Vite types. Frontend checks/build and Node audit now pass. |
| P1 | Invoice PDF preprocessing required `pdf2image`, absent from `requirements.txt`; two PDF regression tests failed. | Declared `pdf2image==1.17.0`; multi-page PDF regression tests now pass. OS Poppler remains a runtime prerequisite for PDF rendering. |
| P2 | Test modules expected `backend/data/sample/sample_transactions.csv`, but the archive omitted it; initial full run had 19 failures (sample-file failures plus the two PDF failures). | Generated the 253-row synthetic sample with the included generator and included it in the final checkpoint. No private data was used. |
| P2 | Default CORS origins were `*` while credentials were enabled. | Restricted defaults to local Vite origins and added a regression test. Production deployments must configure exact origins. |
| P2 | Several stale direct dependency pins were flagged by the advisory scan. | Patched PyJWT, pypdf, python-multipart and pytest. Remaining Python advisories are listed above and in the remaining-work checklist. |
| P3 | The production JavaScript chunk is larger than Vite's 500 kB advisory threshold. | Not changed; code splitting would be a separate UI/build optimization and is not required for correctness. |

No unrelated refactoring or experimental-to-production integration was performed.

## 7. Feature and evidence boundaries

**Verified by commands/tests:** frontend TypeScript and production build; FastAPI startup/docs/health/OpenAPI; dataset upload/retrieval/analysis with synthetic data; API authentication/authorization cases; backend unit/route tests, including PDF fixture handling, invoice, audit, reports, RAG, security and Phase 9E.3 experimental test modules.

**Present but not fully exercised in a real external environment:** all individual frontend forms/pages as a human-operated browser session; full real PaddleOCR inference/model download; LLM-backed answer generation; third-party identity/data integrations; production multi-organization database behavior; deployment through Docker or a migration system.

**Explicitly incomplete:** Phase 9E.3 source review for Income Tax, Companies Act/MCA, notified AS/Ind AS and ICAI standards; a versioned/source-linked deterministic Indian compliance engine; a fresh authorized India invoice holdout and any Indian-document OCR evaluation; the requested diagnostic-only CORD tax analysis and development-split stage-latency experiments noted in the handoff. CORD is Indonesian; it is not evidence of Indian GST invoice accuracy. Arithmetic-only checks do not establish legal GST compliance. No legal or compliance result is claimed.

## 8. Archive comparison and integrity

The uploaded source archive was left unchanged; its SHA-256 remains `9104ff55b6b68f9f1442fc7d123c54b095387ab2f7240e29efe3afdc24dd58a7`.

Compared with the original 327-file archive, the final checkpoint adds the synthetic sample CSV, this verification report, and a remaining-work checklist. It updates the checkpoint README/manifest, frontend Vite package and lockfile, pnpm build-script policy, Vite config, backend dependency pins, backend default CORS config, and the CORS regression test. No original source file was deleted. Test-generated reports/datasets/logs, build outputs, caches, virtual environments, credentials, raw CORD material and private financial data are excluded.

The refreshed manifest hashes each included file except itself. The final ZIP passes `unzip -t`, extracts independently, and has a separate SHA-256 sidecar.
