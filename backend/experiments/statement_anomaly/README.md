# Statement-anomaly benchmark: FCAS (R-TXN-05) against LedgerIQ's existing detectors

**Question.** On bank statements, does the FCAS review score find kinds of unusual payments that LedgerIQ's existing detectors miss, and at what false-positive cost?

## Protocol

This protocol was written before the evaluation run.

- **Data.** Synthetic SME bank statements, generated with a fixed seed by `run_benchmark.generate(seed)`:
  - 90 days per statement.
  - 8 regular suppliers, each with its own typical amount (log-uniform ₹3k–₹60k, ±5% noise, paid every 6–14 days).
  - Monthly rent, salaries, utilities, software and bank charges.
  - 5 customers' receipts.

  Each statement has 7 injected, labelled anomalies:

  | Type | Injected | What it is |
  |---|---:|---|
  | `peer_spike` | 2 | A regular supplier is paid 3–6× its own usual amount. Often below the account-wide 5×-median rule. |
  | `global_spike` | 1 | A payment of 8–15× the account's median payment |
  | `burst` | 3 | Three extra payments to one supplier within 2 days, at normal amounts |
  | `new_party` | 1 | A first-time payee at 1.0–1.5× the 90th-percentile payment |

- **Seeds.** Evaluation seeds 0–29 (30 statements). Seed 1000 was used only to check that labels survive preprocessing. Nothing was tuned on any seed.
- **Methods.** Every method uses the production code path: preprocessing → classification → anomaly stage → audit rules / `app/services/fcas_statement.py`.

  | Method | Definition |
  |---|---|
  | Rules | Production R-TXN-01..03: ≥ 5× median and > ₹10k; category z ≥ 3; ±3σ |
  | Isolation Forest | The production anomaly stage: 200 trees, contamination 0.05, random_state 42. Reported by R-TXN-04. |
  | Production default | Rules ∪ Isolation Forest (what LedgerIQ reports without FCAS) |
  | FCAS | R-TXN-05 with its provisional thresholds: score ≥ 0.5 and top 5% of the direction; peer = normalised payee; 7-day velocity window |
  | Production + FCAS | Production default ∪ FCAS (what LedgerIQ reports with R-TXN-05 enabled) |
  | Random | The same number of rows as FCAS flags, chosen at random |

- **Metrics.** Per transaction:
  - confusion matrix, precision, recall, F1 and false-positive rate;
  - recall by anomaly type;
  - PR-AUC (average precision) for the two continuous scores, FCAS and Isolation Forest;
  - per-seed mean ± SD.

## Threats to validity

Disclose these with any result.

- The generator and the anomaly types were designed by the same author as the FCAS adaptation. The types reflect patterns an auditor would want to review, but they favour detectors with peer and frequency context. They are **not** real fraud or error labels.
- The weights come from the Phase 9B specification and were not fitted here. The thresholds are provisional. Different thresholds give different precision/recall trade-offs.
- Statements are synthetic and short (≈ 135 rows). Real statements have messier descriptions, which weakens payee normalisation.
- One generator family only. There is no real labelled SME dataset in this project.

## Reproduce

```
cd backend
python -m experiments.statement_anomaly.run_benchmark
```

The run writes `results/results.json` (all numbers, per-seed detail, environment) and `results/RESULTS.md`.
