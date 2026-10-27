# UCI Online Retail II — analytics arithmetic validation

This experiment checks the existing LedgerIQ analytics aggregation against real UCI Online Retail II invoice lines. It is isolated under `backend/experiments/`; it does not alter production services, model weights, database schemas, APIs, or OCR behavior.

## Source and access

- **Selected source:** UCI Online Retail II, dataset 502, by Daqing Chen, [official record](https://archive.ics.uci.edu/dataset/502/online+retail+ii), [DOI](https://doi.org/10.24432/C5CG6D). UCI states **CC BY 4.0**. The official downloadable archive contains `online_retail_II.xlsx`.
- **Overlap comparator only:** UCI Online Retail, dataset 352, [official record](https://archive.ics.uci.edu/dataset/352/online+retail), [DOI](https://doi.org/10.24432/C5BW33), also CC BY 4.0. It is read only to measure duplicate-preserving, all-column row-fingerprint overlap with the shared later period.
- Provide attribution when reusing either source: Chen, D. (2012). *Online Retail II* [Dataset]. UCI Machine Learning Repository. https://doi.org/10.24432/C5CG6D. Licensed CC BY 4.0.
- Do not add the raw workbooks to the repository or distribute them in a project checkpoint. Keep them in a private temporary working directory and retain only hashes, quality summaries, and aggregate results.

## Method

The Online Retail II workbook uses the actual headers `Invoice`, `Price`, and `Customer ID`, whereas the existing Online Retail adapter expects `InvoiceNo`, `UnitPrice`, and `CustomerID`. The runner explicitly renames those three headers in memory before using the existing adapter. It does not modify that adapter or the application schema.

The first Online Retail II worksheet extends through 2010-12-09, overlapping the date range of dataset 352. The arithmetic evaluation therefore filters strictly to **2009-12-01 through 2010-11-30**, with 2010-12-01 as an exclusive cutoff. It retains all rows, including duplicate-looking lines, cancellation invoices, negative quantities/returns, missing customer IDs, and missing descriptions. It uses no synthetic examples and does not invent labels.

The tested feature is the existing `backend/app/services/analytics.py` calculation of positive line value, negative line value, net value, average line value, monthly aggregates, and line counts. The independent reference uses Python `Decimal` on the source `Quantity × Price` values and rounds displayed totals to £0.01 with `ROUND_HALF_EVEN`, matching Python's existing `round(..., 2)` convention. Amounts are **GBP merchandise invoice-line values**, not bank cash movements.

There is no model fitting and therefore no train/validation/test split. The date cutoff prevents the evaluated records from overlapping the existing dataset 352 period. The shared later period is used only for overlap measurement, not for the arithmetic comparison. Overlap compares fingerprints over all eight normalized fields and preserves duplicate multiplicity; it is a high-confidence 64-bit fingerprint check, not a cryptographic identity proof.

## Reproduce

Download both archives from their official UCI records into a temporary directory, extract the XLSX files, then run from the `backend/` directory with project dependencies installed:

```bash
PYTHONPATH=. python experiments/uci_online_retail_ii_analytics/run_validation.py \
  --online-retail-ii /tmp/online_retail_II.xlsx \
  --online-retail /tmp/Online\ Retail.xlsx \
  --online-retail-ii-archive /tmp/online_retail_ii.zip \
  --online-retail-archive /tmp/online_retail.zip \
  --retrieved-on YYYY-MM-DD \
  --output-dir experiments/uci_online_retail_ii_analytics/results
```

The run writes `results/results.json` and `results/RESULTS.md`. The JSON records the source URLs, dataset IDs, workbook/archive SHA-256 values, sheet-level quality profiles, overlap counts, exact aggregate outputs, and environment versions. Raw workbooks are not copied into the output directory.

## Scope limits

A passing result validates only the arithmetic of these generic aggregation functions on this UK retailer's historical invoice-line records. It does not establish fraud accuracy, anomaly quality, business cash-flow accuracy, classification quality, financial-risk validity, audit effectiveness, Indian-company coverage, GST compliance, or Indian invoice OCR accuracy. The dataset contains no verified fraud labels. Cancellation and return records are operational records, not confirmed fraud.
