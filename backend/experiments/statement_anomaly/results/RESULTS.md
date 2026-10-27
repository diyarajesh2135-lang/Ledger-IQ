# Synthetic statement-anomaly benchmark — results

30 synthetic statements (seeds 0–29), 4199 transactions, 210 injected anomalies (5.0%): peer_spike 60, global_spike 30, burst 90, new_party 30. Thresholds fixed in advance; no tuning on these seeds.

**The labels are synthetic.** These numbers describe behaviour on injected patterns, not real-world fraud or error detection.

| Method | TP | FP | FN | Precision | Recall | F1 | FPR | Flags / statement |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Rules R-TXN-01..03 | 70 | 178 | 140 | 0.282 | 0.333 | 0.306 | 0.045 | 8.27 |
| Isolation Forest (R-TXN-04 model) | 74 | 298 | 136 | 0.199 | 0.352 | 0.254 | 0.075 | 12.4 |
| Production default (rules ∪ IF) | 74 | 298 | 136 | 0.199 | 0.352 | 0.254 | 0.075 | 12.4 |
| FCAS (R-TXN-05) | 84 | 25 | 126 | 0.771 | 0.400 | 0.527 | 0.006 | 3.63 |
| Production + FCAS | 88 | 301 | 122 | 0.226 | 0.419 | 0.294 | 0.075 | 12.97 |
| Random (FCAS budget) | 7 | 102 | 203 | 0.064 | 0.033 | 0.044 | 0.026 | 3.63 |

Recall by anomaly type:

| Method | peer_spike | global_spike | burst | new_party |
|---|---:|---:|---:|---:|
| Rules R-TXN-01..03 | 0.48 | 1.00 | 0.03 | 0.27 |
| Isolation Forest (R-TXN-04 model) | 0.52 | 1.00 | 0.03 | 0.33 |
| Production default (rules ∪ IF) | 0.52 | 1.00 | 0.03 | 0.33 |
| FCAS (R-TXN-05) | 0.68 | 1.00 | 0.01 | 0.40 |
| Production + FCAS | 0.68 | 1.00 | 0.03 | 0.47 |
| Random (FCAS budget) | 0.02 | 0.00 | 0.04 | 0.07 |

Ranking quality (PR-AUC over all transactions): FCAS score 0.491, Isolation Forest score 0.238; a random ranking scores ≈ the prevalence 0.050.

Per-seed mean ± SD — precision / recall: Rules R-TXN-01..03 0.36±0.17 / 0.33±0.15; Isolation Forest (R-TXN-04 model) 0.22±0.07 / 0.35±0.14; Production default (rules ∪ IF) 0.22±0.07 / 0.35±0.14; FCAS (R-TXN-05) 0.79±0.15 / 0.40±0.13; Production + FCAS 0.25±0.07 / 0.42±0.14; Random (FCAS budget) 0.06±0.14 / 0.03±0.08

Environment: Python 3.13.1, numpy 2.2.1, pandas 2.2.3; run time 10.4 s. Regenerate with `python -m experiments.statement_anomaly.run_benchmark` from `backend/`.
