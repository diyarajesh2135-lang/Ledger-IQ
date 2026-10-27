# Dataset suitability and next-experiment report

## Decision

UCI Online Retail II is useful for a **new, isolated numerical validation of LedgerIQ’s existing analytics** because it supplies a real earlier period not present in the existing UCI Online Retail workbook. The 2009-12-01–2010-11-30 rows are distinct by date from the old dataset’s 2010-12-01 start. The selected experiment completed and matched an independent Decimal reference to the penny across aggregate totals, the mean line amount, all 12 monthly summaries, and row counts. This does **not** establish fraud accuracy, bank cash-flow accuracy, India-specific performance, or a production improvement.

The UCI Online Retail II record is on UCI’s archive host; the older `www.ics.uci.edu/dataset/502/...` link supplied in the brief now returns a page-not-found. The current [official UCI record](https://archive.ics.uci.edu/dataset/502/online+retail+ii) lists a 43.5 MB workbook, 1,067,371 instances, missing values, 2009–2011 coverage, and a CC BY 4.0 license [1]. The workbook download succeeded from UCI’s direct archive. The raw workbooks were staged under `/tmp` for this run and are **not** in the project or final checkpoint.

## Dataset-to-feature mapping

| Dataset and origin | Unit, fields, labels | Access and license | Suitable LedgerIQ use | Main limits / next implementation |
|---|---|---|---|---|
| **UCI Online Retail, ID 352 — UK** [2] | Invoice/product line. `InvoiceNo`, `StockCode`, `Description`, `Quantity`, `InvoiceDate`, `UnitPrice`, `CustomerID`, `Country`. No fraud/chargeback label. Cancellation prefix is an operational marker, not fraud ground truth. | Official workbook download succeeded. UCI states CC BY 4.0 [2] [3]. | Existing historical transaction-line analytics and unlabeled anomaly ranking; a source comparator for Online Retail II. | Same UK retailer and shared period as ID 502. Not a supervised fraud benchmark. Existing Phase 9B.1 anomaly experiment should not be repeated merely to re-verify the source. |
| **UCI Online Retail II, ID 502 — UK** [1] | Invoice/product lines; the workbook has two sheets. No verified fraud label. Actual workbook headers are `Invoice`, `StockCode`, `Description`, `Quantity`, `InvoiceDate`, `Price`, `Customer ID`; explicit header renaming is required before using the existing adapter. | Official 43.5 MB archive downloaded successfully; CC BY 4.0 [1] [3]. | Real invoice-line arithmetic, monthly sales/returns summaries, temporal financial analytics, and data-quality checks. It supplies a pre-December-2010 period. | Same retailer and shared later window as ID 352. It is not independent company/domain coverage, has missing customer IDs and duplicate-looking rows, and has no fraud labels. Keep it experiment-only unless a separate compatibility and product-semantics review supports a new production ingestion path. |
| **MCA Corporate Data Management dashboard — India** [4] | Company/financial-year statements by section, including XBRL, Ind AS, AOC-4 and NBFC balance-sheet/P&L sections. No transaction ledger or adjudicated labels. | Dashboard page is public and shows financial statement sections and CSV export controls. The live page presents a CAPTCHA; a successful export was not obtained. Dataset-specific reuse terms, stable schema, keys, and coverage remain unverified [4] [5]. | Potential company-year ratio/trend analysis, statement consistency checks, and audit-support research after authorized export and schema/terms review. | Company-level filing data are not bank transactions or SME ledger lines. Do not infer transaction anomaly performance. Do not bypass CAPTCHA/CSRF controls; obtain appropriate access and terms first. |
| **AuroraGate Expense Categorization Challenge — Kaggle, synthetic** [6] | Public metadata lists `train.csv` (8,400 labeled), `test.csv` (3,600 unlabeled), and `sample_submission.csv`; 12,000 synthetic transactions across ten expense classes. Fields listed include transaction ID, date, description, amount, weekday, and train-only category. | Current public data page displays CC0 and the three-file listing [6]. The actual files were **not** downloaded or inspected, so download success and row-level quality are unverified. The overview shows the competition closed 2026-09-08 [7]. | At most, synthetic software/taxonomy prototyping; not the required real-financial-data evaluation. | Excluded from this experiment because Kaggle itself describes the records as synthetic. The data page says solutions use only `train.csv`, while the competition rules say public/free external data are allowed; that policy inconsistency and untested file access add no value here [6] [7]. |
| **Credit Card Fraud Detection — Worldline/ULB, distributed via Kaggle; European** [8] | Real card-transaction rows. Kaggle describes 284,807 records, 492 fraud labels, `Time`, `Amount`, PCA fields `V1–V28`, and `Class`. | Public listing exposes `creditcard.csv` and labels its database license “Open Database” / contents “Database Contents” [8]. The 150.83 MB file was not downloaded; exact content reuse rights and file access were not tested. | Potential isolated imbalanced-fraud ranking research if legal rights and ordinary access are confirmed. Appropriate metrics would include PR-AUC/average precision, precision/recall at a fixed review budget, and calibration—not accuracy alone. | Two-day 2013 cohort; no customer/card/merchant identifiers; opaque PCA inputs limit feature transfer and explanation. It cannot validate customer/merchant velocity or LedgerIQ’s SME feature semantics. |
| **Home Credit Default Risk — Kaggle; loan-level credit risk** [9] | Loan applications with related prior-credit and repayment tables; target is repayment/default risk, not fraud. | Kaggle competition page and rules gate data use behind account/rule acceptance and restrict competition data to competition purposes; no files were obtained [9] [10]. | Separate credit-default research only if authorized; not an AML/fraud or ordinary SME-ledger benchmark. | Relational/as-of joins and time/entity leakage controls are required. No commercial LedgerIQ use is justified by the current competition terms. |
| **SEC Financial Statement Data Sets — United States** [11] | Quarterly filing/fact/presentation tables (`SUB`, `NUM`, `TAG`, `PRE`) derived from XBRL financial statements; no fraud labels. | Public quarterly ZIP listings are on the SEC site. The SEC warns that extraction may contain errors and is not a substitute for the underlying filing [11]. No archive was downloaded. | Public-company statement trends, peer comparisons, and provenance-linked reasonableness checks. | Company-level filed statements, not transactions, invoices, trial balances, or tax mapping. Requires accession/version lineage, unit/dimension normalization, and amendment handling. |
| **Companies House Free Accounts Data Product — UK** [12] | Company accounts documents identified by company number and balance-sheet date, supplied as inline XBRL/XBRL or ZIPs containing iXBRL. | The official page describes free downloadable daily and historic files; electronic filing is incomplete. The page reviewed did not establish an unrestricted dataset-specific commercial license, so terms and third-party/personal-data rights need review [12]. No file was downloaded. | Company-level statement parsing and filed-accounts comparison after a small, authorized parser pilot. | Not transaction-level SME bookkeeping. Filing format/taxonomy varies and filings are not complete coverage. |

## UCI Online Retail II: observed availability, schema, quality, and overlap

The two official UCI archives returned HTTP 200 and were downloaded solely to inspect the selected source and compare it to the existing project source. The ZIP SHA-256 values were recorded in the experiment’s machine-readable results. The project contains only the aggregate report and hashes, not either workbook.

| Observation | Online Retail II, ID 502 | Existing Online Retail, ID 352 |
|---|---:|---:|
| Official workbook rows | 1,067,371 across two sheets | 541,909 |
| Actual sheet row counts | 525,461 (`Year 2009-2010`); 541,910 (`Year 2010-2011`) | One workbook sheet |
| Observed date span | 2009-12-01 07:45 through 2011-12-09 12:50 | 2010-12-01 08:26 through 2011-12-09 12:50 |
| Missing values in later/shared sheet | 1,454 descriptions; 135,080 customer IDs | Same counts |
| Exact duplicate source rows in later/shared sheet | 5,268 | 5,268 |

The first `Year 2009-2010` sheet actually continues through **2010-12-09**, nine days into the second sheet’s start and the existing ID 352 period. I therefore excluded every row dated 2010-12-01 or later from the selected arithmetic evaluation. The resulting non-overlapping period contains **502,938** invoice lines from 2009-12-01 through 2010-11-30. It has 2,821 missing descriptions, 100,207 missing customer IDs, 6,544 exact duplicate source rows, 9,877 cancellation-prefixed invoices, 11,933 negative-quantity rows, 9,879 negative line-value rows, and 3,509 zero-unit-price rows. No invalid dates were found. Rows were retained; duplicate-looking lines and cancellations/returns were not silently removed or labeled as fraud.

For the shared 2010-12-01 onward window, Online Retail II contributes **564,433** rows when both sheets are combined, compared with 541,909 rows in ID 352. All **541,909** ID 352 rows matched an Online Retail II fingerprint over all eight normalized fields, preserving duplicate multiplicity. Online Retail II had 22,524 excess unmatched shared-window fingerprints and ID 352 had none. The fingerprint is a practical high-confidence 64-bit comparison, not a cryptographic proof of row identity. This confirms that ID 352 is not an independent later holdout from Online Retail II. The extra shared-window records include the first sheet’s date overlap and workbook-level differences; they were not used as novel independent test data.

A second data-quality finding is that the ID 352 workbook itself contains 135,080 missing customer IDs and 1,454 missing descriptions, even though UCI’s page labels it as having no missing values [2]. Use the inspected file profile rather than relying solely on that page-level missingness flag.

## Executed next experiment

**Feature:** existing production aggregation in `backend/app/services/analytics.py`. **Dataset:** only the non-overlapping ID 502 invoice lines dated 2009-12-01 through 2010-11-30. **Unit:** invoice/product line, not a bank transaction. **Amount:** `Quantity × UnitPrice` in GBP. This is merchandise line value, not a bank cash movement.

The runner explicitly renamed the workbook’s actual `Invoice`, `Price`, and `Customer ID` headings in memory, then used LedgerIQ’s existing UCI adapter and analytics function. It retained all source rows and compared the application output to an independent Python `Decimal` accumulation from the raw quantity and price. There was no model fitting, label creation, synthetic record generation, or train/test split. Because this was a deterministic arithmetic test, the appropriate baseline was direct independent computation; the date cutoff prevented any overlap with ID 352’s period.

The run evaluated **502,938** rows and passed. The application and independent baseline matched to **£0.00 difference** for positive line value (£9,867,412.94), negative line value (−£705,416.76), net line value (£9,161,996.18), and average line value (£18.22). All 12 monthly inflow/outflow/net totals and monthly line counts matched; there were zero monthly mismatches and maximum monthly error was £0.00. The experiment labels these with the production API’s aggregate names, but they must not be read as proof of actual bank cash flow.

**Conclusion:** keep the experiment isolated. It verifies the arithmetic of the existing generic aggregation on this UK retail period, but does not add a validated production capability or justify changing financial semantics. Production source files, schemas, APIs, classifiers, anomaly models, authentication, and database behavior were not changed. No application tests were added or modified. The independent experiment run is recorded in [`results/RESULTS.md`](../../backend/experiments/uci_online_retail_ii_analytics/results/RESULTS.md) and [`results.json`](../../backend/experiments/uci_online_retail_ii_analytics/results/results.json); reproduction instructions are in the experiment [README](../../backend/experiments/uci_online_retail_ii_analytics/README.md).

## CORD v2 and Indian OCR boundary

A whole-word source search found no CORD/Indonesia reference in `backend/app/` and no application import of the OCR experiment packages. CORD remains a historical/experimental OCR source; the optional `pyarrow` pin is confined to `backend/experiments/ocr_phase9e2/requirements.txt`, not the base backend requirements. Therefore no CORD code or historical report was deleted, and no removal from the active application was needed.

The historical Phase 9E.2 run evaluated 100 Indonesian CORD receipts. On that split, adaptive preprocessing reduced CER from 43.06% to 26.74% while mean latency rose from 16.29 seconds to 27.87 seconds. All arms had 0/40 exact tax-field matches. The report records a preregistration deviation and classifies the work as exploratory. It is **not** evidence for Indian GST invoice OCR. The separate Indian OCR workstream still needs authorized Indian invoice images, field annotations, a frozen protocol, and a fresh holdout [13] [14].

## Files changed and validation status

Exact files changed and purpose:

- `backend/experiments/uci_online_retail_ii_analytics/run_validation.py` — reproducible source profiling, overlap check, production-analytics call, and independent Decimal comparison.
- `backend/experiments/uci_online_retail_ii_analytics/README.md` — access, license, schema mapping, methodology, reproduction, and limits.
- `backend/experiments/uci_online_retail_ii_analytics/results/RESULTS.md` and `results/results.json` — executed run’s aggregate results, source hashes, quality profiles, and machine-readable details.
- `docs/phase9e3/EXISTING_APPLICATION_AUDIT.md` — feature status, existing dataset/model evidence, gaps, and exact CORD boundary.
- `docs/phase9e3/DATASET_SUITABILITY_REPORT.md` — verified dataset source comparison, mapping, experiment, and next steps.
- `docs/phase9e3/REMAINING_WORK.md` and `docs/phase9e3/SESSION_HANDOFF.md` — dated record of completed work and remaining India-first items.
- `CHECKPOINT_README.md` — navigation to the new audit and experiment.
- `CHECKPOINT_MANIFEST.md` — refreshed hashes for the final checkpoint contents.

No application test was added or modified because no production behavior was integrated. The experiment itself imported the existing production analytics function and passed the real-data comparison. The earlier full backend suite recorded **264 passed, 2 skipped, 0 failed**. To verify this experiment did not alter unrelated features, SHA-256 comparison against the previously verified checkpoint found **0 differences across all 92 files under `backend/app/` and `backend/tests/`**. The full suite was not rerun; the base sandbox lacked `pydantic-settings`, so the experiment ran in a disposable environment matching the project’s pandas, NumPy, Pydantic and settings pins. No presentation file was modified.

## Next steps

1. If transaction fraud evaluation is the priority, first resolve exact access and reuse rights for the ULB-labeled card dataset, then confirm that its opaque PCA features answer a useful LedgerIQ question. Do not use Kaggle competition datasets outside their terms.
2. For company-level financial analysis, pursue appropriate MCA export access and written terms. Ingest a small authorized sample only after defining the financial-statement concept crosswalk and entity/year holdout. SEC and Companies House are useful non-Indian company-filing alternatives, not transaction ledgers.
3. Strengthen core financial analysis with authorized SME ledgers and independent reconciliation/reference calculations for balances, duplicates, and period totals. UCI retail data cannot validate bank cash-flow semantics or Indian business accounting.
4. Keep India invoice OCR separate. Obtain permissioned Indian GST invoice images and annotations; measure field exact match, numeric accuracy, arithmetic consistency, review rate, and latency on a fresh holdout. Do not use CORD to claim Indian accuracy or GST compliance.

## References

[1]: https://archive.ics.uci.edu/dataset/502/online+retail+ii "UCI Machine Learning Repository — Online Retail II, dataset 502"
[2]: https://archive.ics.uci.edu/dataset/352/online+retail "UCI Machine Learning Repository — Online Retail, dataset 352"
[3]: https://creativecommons.org/licenses/by/4.0/ "Creative Commons Attribution 4.0 International"
[4]: https://mcacdm.nic.in/gdp_dashboard.php "MCA Corporate Data Management — GDP Financial Statement dashboard"
[5]: https://mcacdm.nic.in/data-dissemination "MCA Corporate Data Management — Data Dissemination"
[6]: https://www.kaggle.com/competitions/aurora-gate-expense-categorization-challenge/data "Kaggle — AuroraGate Expense Categorization Challenge data page"
[7]: https://www.kaggle.com/competitions/aurora-gate-expense-categorization-challenge/overview "Kaggle — AuroraGate overview and evaluation"
[8]: https://www.kaggle.com/datasets/mlg-ulb/creditcardfraud "Kaggle — Credit Card Fraud Detection, Worldline/ULB"
[9]: https://www.kaggle.com/competitions/home-credit-default-risk/data "Kaggle — Home Credit Default Risk data page"
[10]: https://www.kaggle.com/competitions/home-credit-default-risk/rules "Kaggle — Home Credit Default Risk competition rules"
[11]: https://www.sec.gov/data-research/sec-markets-data/financial-statement-data-sets "U.S. SEC — Financial Statement Data Sets"
[12]: https://download.companieshouse.gov.uk/en_accountsdata.html "Companies House — Free Accounts Data Product"
[13]: ../phase9e2/PHASE9E2_RESULTS_REPORT.md "LedgerIQ Phase 9E.2 — CORD v2 results"
[14]: ../phase9e3/SESSION_HANDOFF.md "LedgerIQ Phase 9E.3 — portable checkpoint handoff"
