# Financial Contextual Anomaly Score (FCAS)

FCAS is an interpretable **unsupervised review-prioritization score**. It is not a fraud probability and it does not label records as fraud.

## Score

For a transaction `i`, the final score is:

```text
FCAS(i) = 0.40 A(i) + 0.30 P(i) + 0.20 V(i) + 0.10 T(i)
```

All components are clipped to `[0, 1]`.

### Robust amount deviation

Using only the historical fitting period:

```text
A(i) = clip(|amount(i) - median(amount)| / (6 * MAD(amount)), 0, 1)
```

`MAD` is the median absolute deviation. If `MAD = 0`, the denominator becomes `max(0.01 × |median|, 1)` so a constant historical series is stable and a materially different amount can still receive a high component.

### Peer deviation

The peer group is the customer identified by `customer_id`. For customers with at least five historical observations:

```text
P(i) = clip(|amount(i) - median(amount_customer)| /
            (6 * MAD(amount_customer)), 0, 1)
```

Sparse customers and missing customer IDs use the global amount component as a fallback. Missing IDs are not treated as suspicious.

### Causal velocity deviation

For a one-hour trailing window, `count_1h(i)` is the number of earlier observations for the same known customer within the preceding hour. The current row is not included before its feature is calculated. The baseline is `n_customer / 24`; velocity deviation is:

```text
V(i) = clip(max(0, count_1h(i) - baseline_customer) /
            (6 × max(MAD(historical one-hour counts), 1)), 0, 1)
```

Rows without a customer ID receive `V(i) = 0`. Evaluation rows are processed in timestamp order, so future rows cannot affect earlier rows.

### Temporal deviation

For customers with sufficient history, the reference time is the historical median hour-of-day. Circular hour distance is divided by 12 and clipped:

```text
T(i) = clip(circular_hour_distance(hour(i), median_customer_hour) / 12, 0, 1)
```

Sparse and unseen customers receive `T(i) = 0`.

## Fixed weights and sensitivity

Weights sum to one and are fixed before evaluation. They prioritize robust monetary deviation, then customer context, then velocity and time-of-day context. Phase 9B reports sensitivity at 1%, 5%, and 10% review budgets rather than tuning weights against the held-out period.

## Data policy

Negative amounts, negative quantities, returns, and cancellation-prefixed invoice IDs remain in the data. They are not automatically anomalous. Missing descriptions and customers are reported as data-quality conditions. Only missing transaction date or derived amount is excluded from the chronological experiment because those rows cannot be evaluated causally.

## Limitations

UCI Online Retail contains no verified fraud label. FCAS results therefore describe review ranking and controlled synthetic perturbation behavior only. The UCI rows are line items, not necessarily independent transactions. Customer IDs are incomplete. The velocity baseline is intentionally simple and should be recalibrated only in a later, pre-registered experiment.
