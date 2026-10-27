# LedgerIQ

An accounting and transaction-audit workspace for startups, founders, finance teams and chartered accountants.

The workflow is: create an audit, import a CSV, map its columns and validate it, run documented checks, review findings with their evidence, ask the assistant, record decisions, and save a report. Everything stays linked to the audit, so reopening it later shows the same data, results, decisions and reports unless something was deliberately changed or re-run.

LedgerIQ supports professional judgement; it does not certify compliance, determine fraud, or replace a Chartered Accountant.

---

## 1. Using it

| Area | What it is for |
|---|---|
| **Overview** | Open findings by severity, audits waiting for data, a run or a review, recent reports and activity. Every number comes from stored records. |
| **Audits** | One audit = a name, a period, an imported dataset, thresholds, runs, review decisions and reports. |
| ↳ Import wizard | Upload → map columns → validate → import. Nothing is stored until you confirm. |
| ↳ Workspace | Tabs: Summary · Findings · Transactions · Invoices (reconciliation) · Data quality · History. Finding and transaction details open in a side panel. |
| **Transactions** | Search every imported transaction across datasets, with the findings that refer to it. |
| **Reports** | Library of frozen reports; each one opens as a document and downloads as PDF, CSV (findings) or JSON. |
| **Policies** | Policy documents, their extracted text, and the approval limits found in them. Limits apply only after you approve them. |
| **Settings** | Organisation members, account, security events and diagnostics (both admin only). |
| **Ask LedgerIQ** | The assistant (bottom-right button). It knows which audit, finding or transaction you have open. |

---

## 2. Architecture

```text
client/ (React 19 + Vite + Tailwind 4)                backend/ (FastAPI, Python 3.12)
  pages/Overview, Audits, Workspace, ImportWizard       app/imports/      parsing · fields (mapping, value parsers) · validation · service
  pages/Transactions, Reports, Policies, Settings       app/audit/        engine · rules · jobs · store · workspace · report
  components/Assistant (drawer), workspace/*                              policy_rules · reconciliation · ai · versions · models
  lib/api.ts (typed client; no secrets in the browser)  app/assistant/    service (intent → deterministic tools → optional LLM narrative)
                                                         app/api/routes/   imports · workspace · library · policies · assistant · rag · invoices · security
                                                         app/db.py         SQLite with numbered, additive migrations
```

**Storage.** Source files stay on disk: the original import under `data/imports/<id>/`, policy documents under `data/rag/`, invoices under `data/invoices/`. Derived records live in SQLite at `data/ledgeriq.db`:

| Table | Holds |
|---|---|
| `imports` | Uploaded file metadata and sha256, encoding, delimiter, headers, mapping, options, and the full validation report |
| `transactions` | Normalised rows: date, signed amount (also in paise), debit/credit, reference, counterparty, balance, fingerprint, source row, raw source values; status `accepted` or `skipped_overlap` |
| `audits` | Name, period, dataset, thresholds (`config_json`), archive flag |
| `audit_runs`, `run_events`, `run_flags` | Executions with cache key, inputs, stage timings, errors and immutable result; event log; transaction ↔ finding links |
| `reviews`, `review_events` | Current decision per finding, plus an append-only history |
| `policy_rules` | Proposed, approved, rejected and superseded rules, each with its source sentence and a version number |
| `audit_reports`, `reports` | Frozen report snapshots; rendered PDF/CSV/JSON files with their sha256 |
| `conversations`, `messages` | Assistant conversations (per user) |
| `llm_calls` | Provider, model, prompt version, status, latency, tokens and cost (metadata only) |
| `activity` | Activity feed |

Migrations run at startup (`PRAGMA user_version`; schema v2) and only add tables and columns. Existing runs are given an audit workspace automatically, and their earlier review decisions are carried over.

Every request gets a correlation id. It appears in the `X-Request-ID` header, in every log line, and in the body of unexpected 500 errors.

---

## 3. CSV import

1. **Upload.** CSV, TSV or XLSX up to 25 MB and 200,000 rows.
   - Encoding is detected: UTF-8 (with BOM) or CP1252.
   - The delimiter is sniffed.
   - The header row is found even below preamble lines.
   - Binary files and empty files are rejected with a clear message.
2. **Map.** Fields: date, description, amount *or* debit + credit, Dr/Cr indicator, currency, reference, account, counterparty, category, running balance.
   - Suggestions come from header synonyms (marked "detected") or from the values ("guessed — confirm").
   - Options: date format (auto-detected, day-first preferred), sign convention, decimal mark, default currency, and what to do with rows already imported.
3. **Validate.** Problems are reported at three levels:
   - **Blocking** (must fix): no date column; no amount; both Amount and Debit/Credit mapped; one column mapped twice; unreadable dates; mixed currencies (choose one to import).
   - **Errors** (row rejected, listed with its source line): no date, unreadable date, non-numeric amount, debit and credit both filled.
   - **Warnings** (row kept): exact repeats; rows already imported; ambiguous day/month order; every amount having the same sign; a running balance that only reconciles with the sign flipped; missing descriptions; zero amounts; dates outside the audit period.

   The report shows totals, inflow, outflow, net and a normalised preview. Importing with rejected rows needs explicit confirmation.
4. **Commit.** Validation runs again from the stored file. The transactions, mapping and report are then saved in a single transaction.

**Duplicate strategy.** A row's fingerprint is its date, amount in paise, normalised description and normalised reference.
- Repeats inside one file are **kept** and left to the audit rules, because two identical payments can be legitimate.
- Rows already imported in an earlier file are kept by default. If you choose to skip them, they are stored as `skipped_overlap` with a pointer to the earlier row, never deleted. Only as many rows are skipped as already existed.
- Re-uploading the exact same file shows a warning.
- The previous one-step uploader silently dropped rows that looked like duplicates. It now keeps them too.

---

## 4. Audit rules (ruleset `2026.10.5`)

Each rule's purpose, inputs, criterion and limitations are recorded in `app/audit/rules.py` and shown in the finding panel and the report. Severity is set by the rule, never by AI.

| Rule | Checks | Runs when |
|---|---|---|
| R-PER-01 | Transactions outside the audit period are listed and excluded from every other check | A period is set |
| R-TXN-01 | Amount ≥ N× the median of the same direction and above a minimum (defaults 5× and ₹10,000) | Always |
| R-TXN-02/03 | ≥ 3σ from the category mean or from all receipts/payments | Always |
| R-TXN-04 | Isolation Forest outlier (LOW, low confidence) | 10 or more rows |
| R-TXN-05 | **FCAS** review score: robust (median/MAD) deviation for the account and for the same payee or payer, plus repeat payments within 7 days. Reported when ≥ 0.5 and in the top 5% of its direction; rows already reported by R-TXN-01..04 are not repeated. See `docs/fcas/FCAS_IN_LEDGERIQ.md`. | Enabled in the audit settings (on in the demo audit); at least 10 rows per direction |
| R-DUP-02 | Exact duplicate rows (date, amount, description, reference) | Always |
| R-DUP-01 | Same payee and amount within a window (default 7 days, ≥ ₹1,000); clusters already reported by R-DUP-02 are not repeated | Always |
| R-REF-02 | Same reference on transactions with a different date or amount | The file has references |
| R-BAL-01 | Previous balance + amount ≠ stated balance (₹1 tolerance; detects oldest-first or newest-first order) | The file has balances |
| R-REF-01 | Payments ≥ the document threshold with no reference | The file has references |
| R-RND-01 | Large round-amount payments | Opt-in |
| R-CF-01/02/03 | Negative net flow; outflow > 85% of inflow; operating expenses > 50% of inflow | Always |
| R-DQ-01 | Source rows that were rejected at import | Always |
| R-INV-01/02/03 | Invoice without a confirmed payment; invoice fails validation; possible duplicate invoice | Invoices uploaded |
| R-DOC-01 | Payments ≥ the threshold with no invoice of matching total | Opt-in |
| R-POL-01 | Payments in the amount band of an **approved** policy rule (AI can optionally judge which payments the rule covers) | Approved rules exist |

Thresholds can be changed per audit under ⋯ → Audit settings. A check whose prerequisites are missing is shown as *skipped*, with the reason.

**Findings.** Each finding has:
- a stable id (so decisions carry over to re-runs);
- the rule and its criterion, purpose and limitations;
- evidence grouped as observed, calculated, retrieved, or AI interpretation;
- the affected transactions;
- confidence and the reason for it;
- a recommended action.

**Review actions:** mark reviewed, confirm issue, needs evidence, inconclusive, dismiss (a reason is required), record corrective action, reopen, add note. Each action is appended to `review_events`. Dismissing a finding records your judgement; it is not presented as proof that the transaction was legitimate.

---

## 5. Caching and reports

**Audit cache key.** This is sha256 of canonical JSON (sorted keys) covering:
- organisation and audit id;
- dataset id and content sha256;
- normalised thresholds and period;
- engine, ruleset and result-schema versions, and the static rule configuration;
- prompt versions and AI provider/model (when AI is on);
- an invoice fingerprint;
- an approved-policy-rules fingerprint.

Time and user are excluded.

- An identical request returns the stored run (HTTP 200, `cache.hit = true`): no checks re-run and no AI calls. This survives restarts.
- An equivalent request while a run is in progress joins it. This is guarded by an in-process lock and a partial UNIQUE index on queued/running rows.
- Failed runs are never cached. Runs interrupted by a restart are marked failed at startup.
- The workspace explains why a result is out of date, for example "approved policy rules changed" or "the audit settings or period changed".
- **Run again** with nothing changed creates a new run; older runs stay in History.

**Reports.** Generating a report freezes a *snapshot* of the stored result plus the review decisions and history at that moment.
- The snapshot key is sha256(org, audit, run, review state, snapshot version), so generating again with nothing changed returns the same report.
- Downloads are *renditions*, keyed by sha256(report, format, template version). They are rendered once (atomically) and served from disk afterwards, signalled by `X-Report-Cache: hit`.
- A template change re-renders the file only; it never re-runs the audit or calls an LLM.

---

## 6. Ask LedgerIQ (assistant)

1. **Authorise.** The audit, finding or transaction in context must belong to your organisation (otherwise 404). Conversations are private to each user.
2. **Intent.** Deterministic patterns: explain a finding; related transactions; duplicates; unresolved findings; priorities; executive summary; risk score; totals ("how much did we pay to X"); search ("payments above ₹1 lakh"); policy; invoices; propose a review action.
3. **Tools.** Database queries over the stored transactions, the persisted result and review decisions, approved and proposed policy rules, retrieval of policy passages, and invoice matching. **All arithmetic happens in code.**
4. **Output blocks.** Answers are split into labelled blocks: *Facts from your records*, *Calculated by LedgerIQ*, *Interpretation and limits*, *Recommended next steps*. Each block cites source ids (`T42`, `F:DUP-3-4`, `P1`, `PR:…`), and every source expands to its evidence and links to the record.
5. **Optional LLM narrative.** The model sees only those sources, inside `<data>` blocks marked as untrusted. Its reply must:
   - cite only existing ids;
   - contain no number that is not in the sources;
   - not claim to have changed anything.

   An invalid reply is retried and then discarded in favour of the records-based answer, and the user is told. Totals, searches, duplicates, unresolved findings and the score never go through the model.
6. **No silent mutations.** "Mark DUP-… as needs evidence" returns a *proposed action*. You confirm it in the panel, and the normal authorised review endpoint performs it.

Messages containing prompt-injection patterns are refused, and the assistant is rate limited to 30 questions per minute.

---

## 7. Setup

Requires **Python 3.13** (tested on 3.13.1, Windows x64) and **Node 24** (tested on 24.11.1). Don't reuse a virtual environment copied from another machine; create a fresh one.

```powershell
# backend (Windows PowerShell)
cd backend
py -3.13 -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt -c constraints-py313.txt   # pinned direct deps + lock file
pip install -r requirements-ocr.txt                             # optional: invoice OCR (large)
pip install -r requirements-ml.txt                              # optional: neural policy search (PyTorch)
copy .env.example .env
$env:PYTHONPATH="."; python -m uvicorn app.main:app --reload --port 8000

# frontend (project root, second terminal)
npm ci               # exact versions from package-lock.json
npm run dev          # http://localhost:3000
```

On macOS or Linux: `source .venv/bin/activate`, `cp`, and `PYTHONPATH=. python -m uvicorn …`.

Health: `GET /api/v1/health`. Readiness (database and storage): `GET /api/v1/ready`. API docs: `/docs`.

### Configuration (`backend/.env`)

| Variable | Default | Meaning |
|---|---|---|
| `JWT_SECRET_KEY` | empty | Required in production. In development a random secret is generated into `data/security/dev_jwt_secret`. |
| `LLM_PROVIDER` | empty | `openai`, `groq` or `openai_compatible` (with `LLM_BASE_URL`). Empty means rules only. |
| `LLM_API_KEY`, `LLM_MODEL` | empty | Defaults: openai `gpt-6-luna`, groq `openai/gpt-oss-120b`. The key stays on the server. |
| `LLM_REASONING_EFFORT` | empty | e.g. `low` for reasoning models. Parameters a model rejects are dropped and retried automatically. |
| `LLM_PRICE_INPUT_PER_1M`, `LLM_PRICE_OUTPUT_PER_1M` | empty | Optional; enables the cost column in diagnostics. |
| `LLM_TIMEOUT_SECONDS`, `LLM_MAX_RETRIES`, `LLM_MAX_POLICY_CHECKS` | 30, 2, 10 | Safety limits |
| `RAG_EMBEDDING_BACKEND` | auto | `auto`, `sentence-transformers` or `hashing` (offline) |
| `OCR_PREPROCESSING` | baseline | Invoice image preprocessing before OCR. `baseline` (resize, denoise, CLAHE, Otsu, deskew) or `adaptive`: the Phase 9D quality-triggered pipeline, lower CER on CORD v2 but about 70% slower. Shown by `GET /invoices/ocr-status` and stored on each invoice. |
| `AUDIT_WORKERS`, `MAX_UPLOAD_SIZE_MB`, `MAX_ROWS_PER_UPLOAD` | 2, 25, 200000 | |

Optional heavy dependencies:
- **PaddleOCR** (`requirements-ocr.txt`), for reading invoices. Without it, invoice upload returns a clear 503.
- **sentence-transformers** (`requirements-ml.txt`), for better policy search. Without it, an offline hashing fallback is used.

---

## 8. Tests

```powershell
.\scripts\ci.ps1                            # everything below, as CI runs it ($env:LEDGERIQ_PYTHON = your venv's python.exe)

cd backend; python -m pytest -q             # backend (pytest.ini sets the path and leaves out tests/experiments)
python -m pytest tests/experiments          # research experiments (need extra datasets and tools)
npm run check; npm test                     # frontend type check and Vitest unit tests (project root)
npm run test:e2e                            # Playwright: own backend (port 8010) + Vite (3010) on a temporary data dir
```

The end-to-end tests use the installed Chrome. Set `PLAYWRIGHT_CHANNEL=msedge` for Edge, or leave it empty after `npx playwright install chromium`. They never touch `backend/data`, and they force the AI provider off. CI: `.github/workflows/ci.yml` runs `scripts/ci.ps1` on Windows.

The suite runs against a temporary data directory with offline embeddings and a fake LLM, so it makes no paid calls. Main files:

- `test_imports.py`: parsing (preamble, delimiter, encoding, XLSX, binary), value parsing, mapping suggestions, the exact validation counts for `tests/fixtures/bank_statement.csv`, blocking vs error vs warning, mixed currency, sign conventions, overlap and repeat uploads, persistence, idempotent commit.
- `test_workspace.py`: the fixture produces exactly the expected findings (TXN-12 HIGH, BAL-BREAKS at T14, DUPX-3-4, REF reuse on T3/T4/T9, PER-OUTSIDE T17, REF-MISSING, DQ with 3 rejected rows). Also: configurable thresholds, the review audit trail, report snapshots and cached renditions, policy rule approval and versioning, overview, settings, archiving, and upgrade from schema v1.
- `test_audit_engine.py`: rules, the cache key, the **caching acceptance test** (a repeated equivalent request does not increase the LLM call count, including after a simulated restart and when opening reports), invalidation, concurrency, LLM failure, failed runs, organisation isolation, invoices.
- `test_invoice_workflow.py`: generated digital PDFs through the real API (text layer, no mocks): extraction, explainable confidence, structured validation codes, exact and likely duplicates, correction with provenance, re-validation, permissions, storage-failure cleanup. `test_invoice_real_ocr_e2e.py` does the same through real PaddleOCR (opt-in: `RUN_REAL_OCR_TESTS=1`, needs `requirements-ocr.txt`).
- `test_fcas_integration.py`: FCAS adapter and rule R-TXN-05, the unchanged chronological FCAS contract, benchmark reproducibility, and the demo statement through the staged import.
- `test_sprint_security.py` / `test_migration.py`: prompt sanitising, `/rag/query` bounds and unsupported-figure withholding, production secret check, backup-then-migrate.
- `test_security_phase1.py`: registration cannot grant ADMIN or join an existing organisation; invitation rules (single use, expiry, email binding, revocation); the role × permission matrix; cross-organisation 404s; legacy account import; a corrupt account store fails closed; concurrent registrations; spoofed `X-Forwarded-For`.
- `test_assistant.py`: grounded answers, exact totals, citations, validation of LLM output (invented numbers or ids are rejected), proposed actions that do not mutate, conversation privacy, prompt injection.

Frontend unit tests (`client/src/**/*.test.ts(x)`) cover API error mapping, auth permissions, `useData`, and the sign-up form (no role choice).

End-to-end tests (`e2e/smoke.spec.ts`) cover three journeys:
- A new organisation loads the demo audit, reviews a finding and generates a report.
- An admin invites a CA auditor, who joins with the code and cannot import.
- Joining an existing organisation by its ID is refused.

---

## 9. Upgrade notes

- **Accounts and roles (schema v4).** Accounts now live in the database. On first start, the existing `data/security/users.json` accounts are imported unchanged, and the file is left in place but no longer written. If that file cannot be read, sign-in returns 503 and nothing is overwritten. Registration either creates a **new** organisation, whose founder becomes its administrator, or joins an existing one with a single-use **invitation code** from an administrator (Settings → Organisation). The role can no longer be chosen at sign-up. Permissions are defined once in `backend/app/dependencies/permissions.py`:
  - **Accountant:** imports data and maps ledgers.
  - **CA auditor:** decides on findings and approves policy limits.
  - **Both:** run audits, respond to findings and export reports.
  - **Administrators:** everything, plus members, security and diagnostics.
- `X-Forwarded-For` is honoured only from proxies listed in `TRUSTED_PROXIES`.
- Navigation is now Overview · Audits · Transactions · Reports · Policies, plus Settings. Invoices live in each audit's **Invoices** tab. Security and diagnostics are under Settings.
- **Policy limits are no longer applied automatically.** Open each document on the Policies page and approve the limits it contains. Until then, R-POL-01 is skipped and says why.
- Earlier datasets keep working: their transactions are copied into the new table the first time they are used, and each one that already had runs gets an audit named "Audit — <file>".
- Earlier PDF downloads remain in `data/reports/`. New reports are created from the Reports flow.
- API: `/datasets/{id}/audits` still works (it now runs through an audit). The run-centred `/audits/{run_id}/*` endpoints were replaced by `/audits/{audit_id}/*`, `/runs/{run_id}` and `/reports/{report_id}/*`.

## 9a. Invoices (review workflow)

Upload in an audit's **Invoices** tab, then open an invoice to review it.
- **Reading.** Digital PDFs are read from their text layer. Images and scanned PDFs need PaddleOCR (`requirements-ocr.txt`); without it the server says so (503, and a notice in the tab). Content must match the file extension.
- **Fields.** Each field has a heuristic confidence (label evidence, OCR token confidence, format validity, conflicts, arithmetic) with its reasons. Missing is distinct from low.
- **Validation.** Findings carry codes (`V-TOTAL`, `V-GSTIN`, `V-TAX-STATE`, …). They are consistency checks, not GST compliance.
- **Corrections.** Corrections keep the original value, re-validate and re-check duplicates. *Mark reviewed* records a human review; `VALIDATED` alone means only that the checks ran.
- **Duplicates.** Checked against the organisation's stored invoices: identical file, same supplier GSTIN and normalised number, or weighted similarity. Duplicates are never deleted automatically.

Synthetic demo invoices are in `sample_files/demo_invoices/` (see its README). The demo walkthrough is in `docs/DEMO_GUIDE.md`.

## 10. Known limitations

- Bank and ledger systems are not connected, so an invoice match is a candidate, not proof of payment.
- Categories are assigned automatically from descriptions and are indicative.
- Multi-currency files must be imported one currency at a time; amounts are never converted.
- Audit jobs run on threads inside the API process. Run a single worker process, or move jobs to a separate worker for multi-process deployments.
- **Invoice OCR:**
  - Accuracy on real (especially Indian) invoices has not been evaluated; the real-OCR tests use clean synthetic images.
  - Line items are extracted only where quantity × rate = amount.
  - Field confidence is a heuristic, not a calibrated probability.
- **FCAS (R-TXN-05):**
  - Evaluated only on a synthetic benchmark with injected anomalies; thresholds are provisional.
  - Repeated payments (bursts) are not detected by any detector; the velocity baseline was designed for hourly data.
- GST reconciliation handles reverse charge (kept out of suggested ITC), credit/debit notes (from GSTR-2B `cdnr` or a document-type column or negative amounts; credit notes reduce ITC), and a **keyword flag** for Section 17(5) blocked credit. The 17(5) flag reads only the register's description/ledger text and is not a legal determination. Other rules (time limits under s.16(4), payment within 180 days, place of supply) are not checked.
- The Tally XML export has not been verified by importing it into Tally.
- Prompt-injection safeguards reduce but cannot remove the risk; untrusted text is labelled and delimiters are defused.
