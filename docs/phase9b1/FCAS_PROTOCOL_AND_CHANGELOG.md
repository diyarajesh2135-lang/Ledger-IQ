# Phase 9B.1 FCAS Protocol and Change Log

## Protocol decisions

### Train/holdout comparison

- Eligible rows have a valid parsed `transaction_date` and nonmissing `transaction_amount`; all included methods use the same stable chronological 60/40 split.
- FCAS historical statistics are fitted only on the first 60%. The final 40% is evaluated chronologically.
- The experimental statistical reference freezes median, mean, standard deviation, and category-feature statistics from training. It reproduces the production-shaped rules but does not call the production implementation, because production rules calculate batch thresholds on their input batch.
- Experimental Isolation Forest uses the production-shaped feature set: `amount`, `abs_amount`, category z-score, weekend indicator, day of month, and credit/debit indicator. Training-only category statistics and an `IsolationForest(n_estimators=200, contamination=0.05, random_state=42)` are fitted on the training period. Scores are `-decision_function(evaluation)`, so larger means more anomalous. The native flag is `predict(evaluation)` at the model threshold fitted from training. A separate review budget uses exact top-K ranked evaluation records with stable source-ID tie-breaking; it does not refit or calibrate the model.
- These experimental baselines necessarily differ from the production detector, which fits/batch-calculates on its complete input dataset. Production routes and anomaly API behavior are unchanged.
- Counts of flags are descriptive, not evidence of one model's superiority. The dataset has no verified fraud labels.

### Causal stream and historical initialization

- The held-out stream starts with the customer's training-period events still inside the configured trailing window at the training boundary. Events older than the active window are not retained.
- Evaluation input is explicitly sorted by timestamp and stable identifier. `source_row_id` is used for the UCI benchmark; `experiment_record_id` is used for synthetic copies. Original row indexes are retained in returned score frames for safe joining.
- Each score is computed before the current event is appended. Events at the same timestamp are processed in stable identifier order. This makes tie handling reproducible; it does not imply a real temporal distinction between simultaneous events.
- `reset_stream()` restores a copy of the training-boundary seed, keeping historical statistics and per-pass evaluation state separate.
- Missing customer IDs produce no customer-peer component and no velocity evidence. A global amount component remains available. Known customers below the peer-history minimum retain Phase 9B's documented global robust-amount fallback.

### Synthetic perturbation

- Sample up to 2,000 original evaluation rows using seed 42. Keep all sampled originals unmodified.
- Create up to 100 separate injected copies, chosen deterministically after stable chronological sorting. For nonzero amounts multiply by 8; replace exact zero amounts with 1,000.0.
- Preserve the source identity in `source_row_id` and assign a unique `experiment_record_id` to every original and copy. Set the copy's ground-truth `is_injected` at creation time, not by post-concatenation position.
- Sort by timestamp, normalized customer ID, and unique experiment ID before streaming. The original benchmark evaluation and synthetic copies are independent dataframes.
- All resulting classification/ranking metrics are labeled **synthetic perturbation metrics only**. They do not estimate real-world fraud detection.

### Weight and review-budget sensitivity

The primary configuration remains the Phase 9B weights: `(0.40, 0.30, 0.20, 0.10)` for robust amount, peer, velocity, and temporal components. Three alternatives were predefined in code, not chosen from final holdout performance: amount-heavy `(0.55, 0.20, 0.15, 0.10)`, equal `(0.25, 0.25, 0.25, 0.25)`, and context-heavy `(0.30, 0.35, 0.25, 0.10)`. Results report score distributions, Spearman rank correlation versus primary, top-K overlap/Jaccard, and exact top-K volume at 1%, 5%, and 10%. No alternative is promoted based on the holdout.

### Interpretation and edge cases

- Zero MAD uses a finite floor `max(0.01 × |median|, 1)`. A constant/near-constant amount series remains defined; extreme finite/infinite amounts saturate at the component cap, while missing amounts produce zero robust evidence.
- Sparse groups do not receive customer-specific temporal/velocity components until the minimum history is met. Negative amounts, returns, cancellations, and round values receive no rule-based fraud label; their scores reflect the same deviation formulas as other values.
- Missing IDs never create synthetic peer or velocity evidence.
- `fcas_reason` reports component names exactly when the corresponding component score is at least 0.5. A customer-specific peer reason requires sufficient peer history; a known sparse customer with a nonzero global fallback component is described as a **global fallback peer deviation**. Missing-ID rows cannot receive either peer reason. It is explanatory, not a fraud determination.

## Change log

### Phase 9B.1

- Replaced holdout-fitted experimental Isolation Forest with train-fitted feature statistics/model and later chronological holdout scoring; documented score orientation, native threshold, exact top-K review policy, and production differences.
- Added a training-fitted experimental statistical comparator so rule thresholds do not use the evaluation distribution.
- Seeded causal customer velocity from relevant end-of-training events; made chronological ordering, stable equal-timestamp tie-breaking, state reset, and index alignment explicit.
- Suppressed artificial peer evidence for missing customer IDs; kept the robust global amount signal separate.
- Rebuilt the perturbation sample with immutable originals, unique record IDs, copy-specific labels, chronological ordering, and explicit transformation counts.
- Added prespecified FCAS component-weight sensitivity, top-K overlap/ranking stability, review budgets, and runtime reporting.
- Added regression coverage for causal state, zero MAD/near-constant/extreme values, missing IDs, explanations, evaluation-distribution independence, deterministic tie handling, and output alignment.
- Preserved original Phase 9B results and report in their original paths; new measured output is stored separately in `backend/experiments/results/uci_fcas_phase9b1/`.

## Unresolved issues / limitations

- The dataset has no verified fraud labels; real-world fraud detection quality cannot be estimated.
- The online-retail file is line-item data; customers are missing on some rows; identical-time lines are ordered by a technical ID.
- Synthetic amount multiplication/zero replacement is narrow and artificial.
- The production detector remains batch-fitted by design and is not being changed in this correction phase.
- Runtime/memory readings depend on the host and are descriptive, not performance guarantees.
- Full backend-suite feasibility depends on optional OCR, document, and ML dependencies. Test commands and actual execution outcomes are recorded in the Phase 9B.1 technical report; unexecuted checks are not represented as passing.
