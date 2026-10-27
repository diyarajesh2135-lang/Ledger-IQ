# UCI Online Retail II — LedgerIQ Analytics Arithmetic Validation

**Status:** PASS — executed on real UCI source records; no production code changed.

## Scope

- Evaluated the existing `backend/app/services/analytics.py` calculation functions on the distinct 2009-12-01 through 2010-11-30 Online Retail II period.
- Compared application totals/monthly results to an independent Decimal calculation from original quantity × unit price.
- The other UCI workbook was used only to measure all-column row-fingerprint overlap for the shared period.
- This is merchandise invoice-line arithmetic, not cash-flow validation, fraud evaluation, expense classification, credit risk, or GST/compliance validation.

## Experiment results

- Unique-period rows evaluated: **502,938**
- Period: **2009-12-01 to 2010-11-30**
- Duplicate source rows retained: **6,544**
- Monthly mismatch count (all amounts and row counts): **0**
- Maximum monthly absolute error: **£0.00**

### Aggregate comparison

| Measure | Application | Independent Decimal reference | Absolute difference |
|---|---:|---:|---:|
| `total_inflow` | 9867412.94 | 9867412.94 | £0.00 |
| `total_outflow` | -705416.76 | -705416.76 | £0.00 |
| `net_cash_flow` | 9161996.18 | 9161996.18 | £0.00 |
| `average_transaction_value` | 18.22 | 18.22 | £0.00 |

## Online Retail II overlap check

- Shared-window rows in Online Retail II: **564,433**
- Rows in Online Retail 352: **541,909**
- Matching all-column row fingerprints, duplicate multiplicity preserved: **541,909**
- Online Retail II excess unmatched fingerprints: **22,524**
- Online Retail 352 excess unmatched fingerprints: **0**

Content fingerprints are a practical high-confidence overlap check, not a cryptographic proof; no source row is dropped or deduplicated.

## Interpretation and limits

Passing shows only that the app's generic in/out/net/month aggregation matched independently computed merchandise-line totals to the penny on this one real source period. It does not establish that retail invoice lines are bank transactions, that anomaly or risk flags are correct, or that any fraud/compliance claim is valid. Retailer is UK-based and source values are sterling. Cancellations/returns are retained, not classified as fraud.

Raw workbooks are not included. See `results.json` for source URLs, workbook/archive SHA-256 values, sheet/source-quality profiles, overlap detail, and exact output values.

## Sources

- UCI Online Retail II: https://archive.ics.uci.edu/dataset/502/online+retail+ii (Chen, 2012; DOI https://doi.org/10.24432/C5CG6D; CC BY 4.0).
- UCI Online Retail: https://archive.ics.uci.edu/dataset/352/online+retail (Chen, 2015; DOI https://doi.org/10.24432/C5BW33; CC BY 4.0).
- CC BY 4.0: https://creativecommons.org/licenses/by/4.0/.
