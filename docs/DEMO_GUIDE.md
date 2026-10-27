# LedgerIQ — demonstration guide

Everything below uses **synthetic data committed to the repository**. No private files, real invoices, API keys or network access are needed. The AI assistant runs in "records" mode when no LLM is configured.

## 0. Start (Windows PowerShell)

```powershell
# backend (first time: see README §7 for creating the venv)
cd backend
.venv\Scripts\activate
python scripts\migrate_db.py --check        # schema version; run without --check to back up and migrate
$env:PYTHONPATH="."; python -m uvicorn app.main:app --port 8000

# frontend (second terminal, project root)
npm ci
npm run dev                                  # http://localhost:3000
```

**Optional: image OCR.** Run `pip install -r requirements-ocr.txt` in the backend venv. The first OCR call downloads the PaddleOCR model. Digital PDFs, including all demo invoices, need no OCR.

For a clean demo database, point the backend at an empty folder before starting: `$env:DATA_DIR="C:\ledgeriq-demo\data"`.

## 1. Script (about 12 minutes)

| # | Show | Where | What to say |
|---|---|---|---|
| 1 | Register a **new organisation**. There is no role choice. | `/register` | The founder becomes admin of a new, empty organisation. Nobody can join an existing organisation without an invitation. |
| 2 | **Load demo data** | Audits → Load demo data | Imports the April 2025 Acme Traders statement and runs the audit. |
| 3 | Summary → **Checks performed** | Audit workspace | 20+ deterministic checks. **R-TXN-05 (FCAS)** ran; here it overlaps with R-TXN-01, so it says so instead of repeating findings. |
| 4 | Findings → open **TXN-12** | Findings tab | Evidence (observed, calculated), the rule criterion, confidence reason. Mark reviewed; the trail is kept. |
| 5 | **Invoices** tab: upload `sample_files/demo_invoices/bright_supplies_BS-0451.pdf` | Invoices tab | Read from the PDF text layer (no OCR). Field confidence with reasons; all checks pass. **Checked ≠ reviewed.** |
| 6 | Upload `k_rao_KR-0907.pdf` | Invoices tab | **V-TOTAL**: subtotal + tax ≠ printed total (57,000). Correct the total to **75000** → *Save and mark reviewed*. The checks pass and "Originally read: 57000" is kept. |
| 7 | Upload `bright_supplies_BS-451_copy.pdf` | Invoices tab | **Possible duplicate**: same supplier GSTIN and invoice number after normalising `BS-0451` / `BS/451`. Nothing is deleted. |
| 8 | **FCAS on a statement with injected anomalies**: New audit (period 2025-01-01 to 2025-03-31) → import `sample_files/demo_statements/fcas_demo_statement.csv` → audit settings: tick **R-TXN-05 (FCAS)** → Run | New audit | R-TXN-05 reports **Payment to Sai Packaging ₹37,631.38 (23-02-2025)**, a peer spike (see `sample_files/demo_statements/ANSWER_KEY.md`) that R-TXN-01..04 do not report. Then show the benchmark table (`docs/fcas/FCAS_IN_LEDGERIQ.md`). |
| 9 | **Generate report** → download PDF/CSV | Workspace → Reports | A frozen snapshot of findings, decisions and methodology. |
| 10 | Ledgers & Tally, MIS, GST (Try with sample files) | Workspace tabs, GST page | Existing accounting features. Tally XML is an export file; it has not been verified by importing into Tally. |
| 11 | Settings → invite a **CA auditor** → open the invite link in a private window | Settings → Organisation | Single-use code fixes the role and organisation. The auditor can decide on findings but cannot import or edit invoices; the upload button is hidden and the server refuses with 403. |
| 12 | Assistant: "Which payments may be duplicates?" | Assistant panel | Answers cite records ([T…] ids). Without an LLM it composes from records; with one, invented numbers are rejected. |

## 2. Claims and non-claims

| You can say (evidence) | Do not say |
|---|---|
| Fresh-clone CI equivalent passes: backend, type check, unit, build, E2E (`docs` and the final report) | "Production-ready", "secure", "GST-compliant" |
| FCAS on a preregistered synthetic benchmark: P 0.771 / R 0.400 against production default P 0.199 / R 0.352 | "FCAS detects fraud", any real-world accuracy |
| Real PaddleOCR reads a synthetic invoice image end to end (opt-in test) | "OCR accuracy on Indian invoices" (not evaluated) |
| Field confidence is an explainable heuristic | "Calibrated confidence / probability" |
| Arithmetic and GSTIN-format checks | "Validates GST compliance", "verifies GSTIN registration" |
| Matches are candidates for review | "Invoice is paid" (bank/ledger confirmation is not connected) |

## 3. If something goes wrong

- **Invoice upload returns 503 for an image.** PaddleOCR is not installed. Use the demo PDFs (text layer) or install `requirements-ocr.txt`.
- **Old accounts cannot log in after the upgrade.** Run `python scripts\migrate_db.py` (it backs up first). If `data/security/users.json` is unreadable, the store refuses to start rather than overwrite it.
- **Reset the demo.** Stop the backend and point `DATA_DIR` to a new empty folder. Never delete `backend/data` without a backup.
