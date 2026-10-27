# FCAS in LedgerIQ: what it is, how it is used, how it compares

## 1. What FCAS is

The **Financial Contextual Anomaly Score** is an unsupervised, interpretable **review-prioritisation score**. It was designed in Phase 9B (specification: `docs/phase9b/FCAS_ALGORITHM_SPECIFICATION.md`; implementation: `backend/experiments/fcas/scorer.py`; 19 unit tests in `backend/tests/experiments/test_fcas.py`). It is not a fraud probability.

```
FCAS(i) = 0.40·A(i) + 0.30·P(i) + 0.20·V(i) + 0.10·T(i)        each component clipped to [0, 1]
A  robust amount deviation   |x − median(x)| / (6·MAD(x))
P  peer deviation            the same, against the transaction's own party (customer / payee)
V  velocity                  events for the same party in a trailing window, above that party's baseline
T  time-of-day deviation     circular distance from the party's usual hour
```

- **Robust statistics:** median and MAD, so a few outliers barely move the reference.
- **Peer context:** a payment is compared with what is normally paid to *that* party.
- **Causal velocity:** each row only sees earlier rows.
- **Fixed weights:** set in the specification, not fitted to labels.

**Originality, stated precisely.** The building blocks are standard: median/MAD robust z-scores, peer groups, sliding-window counts. The contribution is the specific combination, its causal construction, and its use as an explainable review score in an audit tool. It is not a new statistical method.

## 2. How LedgerIQ uses it (rule R-TXN-05)

| Item | Location |
|---|---|
| Statement adapter | `backend/app/services/fcas_statement.py` |
| Audit rule | `backend/app/audit/rules.py` → `fcas_findings` (R-TXN-05), wired in `backend/app/audit/engine.py` |
| Switch | Audit setting **"Rank payments that are unusual for their party (R-TXN-05, FCAS)"** (`fcas_check`). Off by default. On in the demo audit. |
| Interface change to FCAS | `FCASModel.score(..., in_sample=True)`. It scores the period the model was fitted on, with velocity causal within the period. The default chronological behaviour and its tests are unchanged. |

**Adaptations for bank statements.** These are provisional choices, documented in the adapter:
- **Peer.** The peer is the counterparty, or the normalised description when there is none ("Payment to Bright Supplies" → "bright supplies"). Payments and receipts are scored separately.
- **Velocity window: 7 days.** Statements carry dates, not times. T is therefore always 0, so the maximum score is 0.9.
- **Minimum peer history: 3 rows** (the UCI experiment used 5). There must be at least 10 rows per direction.
- **Reporting rule.** A transaction is reported when FCAS ≥ 0.5 **and** it is in the top 5% of its direction; ties at the cut-off are included. Transactions already reported by R-TXN-01..04 are not repeated (the check states how many overlapped).
- **Severity.** LOW below 0.75, MEDIUM from 0.75. Status `needs_review`, confidence `low`.
- **Wording.** The finding says why, in accountant language, for example "far from what is usually paid to this party (typical ≈ ₹10,200 over 9 payments)". It also says the score is a review priority, not proof of a problem.

## 3. How it compares (synthetic benchmark)

Protocol: `backend/experiments/statement_anomaly/README.md`, written before the evaluation run. Results: `backend/experiments/statement_anomaly/results/RESULTS.md` and `results.json`. Reproduce:

```
cd backend
python -m experiments.statement_anomaly.run_benchmark
```

The benchmark used 30 seeded synthetic statements (4,199 transactions) with 210 injected anomalies:
- 60 peer spikes: a regular supplier paid 3–6× its usual amount
- 30 global spikes: 8–15× the median payment
- 90 burst payments: 3 extra payments to one supplier within 2 days
- 30 new high-value payees

All methods run through the production code. Thresholds were fixed in advance; nothing was tuned on the evaluation seeds.

| Method | Precision | Recall | F1 | FPR | Flags / statement |
|---|---:|---:|---:|---:|---:|
| Rules R-TXN-01..03 | 0.282 | 0.333 | 0.306 | 0.045 | 8.27 |
| Isolation Forest (R-TXN-04 model) | 0.199 | 0.352 | 0.254 | 0.075 | 12.4 |
| Production default (rules ∪ IF) | 0.199 | 0.352 | 0.254 | 0.075 | 12.4 |
| **FCAS (R-TXN-05)** | **0.771** | **0.400** | **0.527** | **0.006** | **3.63** |
| Production + FCAS | 0.226 | 0.419 | 0.294 | 0.075 | 12.97 |
| Random at the FCAS budget | 0.064 | 0.033 | 0.044 | 0.026 | 3.63 |

Recall by type:

| Method | Peer spike | Global spike | Burst | New party |
|---|---:|---:|---:|---:|
| Production default | 0.52 | 1.00 | 0.03 | 0.33 |
| FCAS | 0.68 | 1.00 | 0.01 | 0.40 |

PR-AUC: FCAS score 0.491, Isolation Forest score 0.238 (random ≈ 0.050). Per-seed mean ± SD of precision / recall: FCAS 0.79 ± 0.15 / 0.40 ± 0.13; production default 0.22 ± 0.07 / 0.35 ± 0.14.

**Reading the results.**
- On these injected patterns, FCAS flags far fewer transactions (3.6 against 12.4 per statement). About three in four of its flags are injected anomalies, against one in five for the existing detectors.
- FCAS recovers more peer-relative spikes.
- Adding FCAS to the production rules raises recall from 0.352 to 0.419.
- **Bursts are not detected by any method** (FCAS 0.01). The velocity baseline inherited from the specification (`peer_n / 24`) was designed for hourly timestamps and does not fit daily statements. This is a known limitation. It was not re-tuned on the evaluation data.

**Real-import check.** `backend/tests/test_fcas_integration.py::test_fcas_demo_statement_produces_findings_beyond_the_existing_rules` imports `sample_files/demo_statements/fcas_demo_statement.csv` (seed 2000, not an evaluation seed) through the staged import. R-TXN-05 reports the injected peer spike "Payment to Sai Packaging ₹37,631.38", which none of R-TXN-01..04 reports. The same test exposed a NaN-counterparty bug in the adapter, which is fixed and covered by a regression assertion. The benchmark path was unaffected: its metrics are identical before and after the fix.

## 4. Limitations and data provenance

- **The labels are synthetic**, generated by the same author as the adaptation, and the anomaly types favour detectors with peer and frequency context. These are not real-world fraud or error rates.
- The thresholds (0.5, top 5%) and adaptations (7 days, 3 peer rows) are provisional. There is no threshold sensitivity study yet.
- The account-level MAD can be very small when many payments share an amount. Then A saturates for every differently sized payment, and sparse parties reuse A as P. Several ordinary payments can score 0.70, and only the top-5% budget keeps them from being reported.
- T is inactive on date-only data.
- The Phase 9B UCI Online Retail run reported in `docs/phase9b/PHASE9B_TECHNICAL_REPORT.md` cites `backend/experiments/results/uci_fcas/results.json`, which is **not in the repository**. Those numbers have not been reproduced here.
