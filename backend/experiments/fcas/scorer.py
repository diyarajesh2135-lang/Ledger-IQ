"""Financial Contextual Anomaly Score (FCAS).

FCAS is an experimental, interpretable unsupervised review-prioritization
score. It is not a fraud probability and does not assign fraud labels.

Historical statistics are fit on the training period only. Scoring explicitly
sorts input chronologically (timestamp, then stable record identifier when
available, then original row order). The velocity stream is initialized with
training events still inside the trailing window at the training boundary, and
each evaluation event is added only after its own score is calculated.
"""
from collections import defaultdict, deque
from dataclasses import asdict, dataclass
from typing import Any, Optional
import math
import numpy as np
import pandas as pd

EPS = 1e-9


@dataclass(frozen=True)
class FCASConfig:
    robust_weight: float = 0.40
    peer_weight: float = 0.30
    velocity_weight: float = 0.20
    temporal_weight: float = 0.10
    velocity_window_hours: float = 1.0
    minimum_peer_observations: int = 5
    mad_scale: float = 6.0
    review_budget: float = 0.05

    def __post_init__(self):
        weights = [self.robust_weight, self.peer_weight, self.velocity_weight, self.temporal_weight]
        if any(not math.isfinite(w) or w < 0 for w in weights) or not math.isclose(sum(weights), 1.0):
            raise ValueError("FCAS component weights must be finite, non-negative, and sum to 1")
        if not 0 < self.review_budget <= 1:
            raise ValueError("review_budget must be in (0, 1]")
        if not math.isfinite(self.velocity_window_hours) or self.velocity_window_hours <= 0:
            raise ValueError("velocity_window_hours must be positive and finite")
        if self.minimum_peer_observations < 1 or self.mad_scale <= 0:
            raise ValueError("minimum_peer_observations and mad_scale must be positive")

    def to_dict(self):
        return asdict(self)


def robust_location_scale(values: Any) -> tuple[float, float]:
    x = pd.to_numeric(pd.Series(values), errors="coerce").dropna().astype(float).to_numpy()
    x = x[np.isfinite(x)]
    if len(x) == 0:
        return 0.0, 0.0
    median = float(np.median(x))
    mad = float(np.median(np.abs(x - median)))
    return median, mad


def robust_deviation(value: Any, median: float, mad: float, scale: float = 6.0) -> float:
    if pd.isna(value):
        return 0.0
    value = float(value)
    if not math.isfinite(value):
        return 1.0 if math.isinf(value) else 0.0
    denominator = max(scale * mad, EPS) if mad > 0 else max(abs(median) * 0.01, 1.0)
    return float(np.clip(abs(value - median) / denominator, 0.0, 1.0))


def _safe_customer(value: Any) -> Optional[str]:
    if pd.isna(value):
        return None
    text = str(value).strip()
    return text if text and text.lower() not in {"nan", "none", "<na>"} else None


def _hour_distance(hour: float, reference: float) -> float:
    distance = abs(float(hour) - float(reference)) % 24
    return min(distance, 24 - distance)


class FCASModel:
    def __init__(self, config: FCASConfig | None = None):
        self.config = config or FCASConfig()
        self.fitted = False
        self.global_amount_median = 0.0
        self.global_amount_mad = 0.0
        self.peer_stats: dict[str, tuple[float, float, float, float, int]] = {}
        self._training_velocity_seed: dict[str, deque[pd.Timestamp]] = {}
        self._velocity_events: dict[str, deque[pd.Timestamp]] = defaultdict(deque)
        self.history_end: Optional[pd.Timestamp] = None

    def fit(self, history: pd.DataFrame) -> "FCASModel":
        required = {"transaction_date", "transaction_amount", "customer_id"}
        missing = sorted(required - set(history.columns))
        if missing:
            raise ValueError(f"FCAS history missing columns: {missing}")
        data = history.copy()
        dates = pd.to_datetime(data["transaction_date"], errors="coerce")
        if dates.isna().any():
            raise ValueError("FCAS fit requires valid transaction dates")
        amounts = pd.to_numeric(data["transaction_amount"], errors="coerce")
        self.history_end = dates.max() if len(dates) else None
        self.global_amount_median, self.global_amount_mad = robust_location_scale(amounts)
        self.peer_stats = {}
        customer_keys = data["customer_id"].map(_safe_customer)
        grouped = data.assign(__date=dates, __amount=amounts, __customer=customer_keys).groupby("__customer", dropna=True, sort=True)
        for customer, group in grouped:
            med, mad = robust_location_scale(group["__amount"])
            group_dates = pd.to_datetime(group["__date"])
            hours = group_dates.dt.hour + group_dates.dt.minute / 60.0
            hmed = float(np.median(hours)) if len(hours) else 12.0
            velocity_counts = self._historical_velocity_counts(group_dates)
            _, vmad = robust_location_scale(velocity_counts)
            self.peer_stats[str(customer)] = (med, mad, hmed, vmad, int(group["__amount"].notna().sum()))

        # Preserve only training events that could still affect a score at the
        # training boundary. Later evaluation timestamps naturally expire them.
        self._training_velocity_seed = {}
        if self.history_end is not None:
            window = pd.Timedelta(hours=self.config.velocity_window_hours)
            seed_rows = pd.DataFrame({"customer": customer_keys, "date": dates}).dropna(subset=["customer", "date"])
            seed_rows = seed_rows[seed_rows["date"] >= self.history_end - window]
            for customer, group in seed_rows.groupby("customer", sort=True):
                self._training_velocity_seed[str(customer)] = deque(sorted(group["date"].tolist()))
        self.fitted = True
        self.reset_stream()
        return self

    @staticmethod
    def _historical_velocity_counts(dates: pd.Series) -> list[int]:
        ordered = sorted(pd.to_datetime(dates).tolist())
        counts = []
        left = 0
        for right, current in enumerate(ordered):
            while left <= right and (current - ordered[left]).total_seconds() > 3600:
                left += 1
            counts.append(right - left + 1)
        return counts

    def _velocity(self, customer: Optional[str], timestamp: pd.Timestamp) -> int:
        if customer is None:
            return 0
        events = self._velocity_events[customer]
        while events and (timestamp - events[0]).total_seconds() > self.config.velocity_window_hours * 3600:
            events.popleft()
        count = len(events)
        events.append(timestamp)
        return count

    @staticmethod
    def _stable_tie_key(data: pd.DataFrame) -> pd.Series:
        # Experiment-created copies get a unique synthetic identity. Otherwise,
        # source_row_id is the stable UCI tie-break; final row order preserves
        # caller order if identifiers themselves are duplicated or unavailable.
        if "experiment_record_id" in data:
            source = data["experiment_record_id"]
        elif "source_row_id" in data:
            source = data["source_row_id"]
        else:
            source = pd.Series("", index=data.index)
        def natural_key(value):
            if pd.isna(value):
                return (2, 0.0, "")
            text = str(value)
            try:
                numeric = float(value)
            except (TypeError, ValueError):
                return (1, 0.0, text)
            if math.isfinite(numeric):
                return (0, numeric, text)
            return (1, 0.0, text)

        return source.map(natural_key)

    def score(self, rows: pd.DataFrame, in_sample: bool = False) -> pd.DataFrame:
        """Score rows after the fitted history (default, as in the Phase 9B experiment).

        ``in_sample=True`` scores the same period the model was fitted on, as an audit of one
        statement does: the no-overlap check is skipped and velocity counts start empty, so each
        row still only sees earlier rows of that period (causal within the period). The robust
        statistics (median/MAD) include the scored rows, which is the purpose of using MAD:
        a few outliers barely move them. Default behaviour is unchanged.
        """
        if not self.fitted:
            raise RuntimeError("Fit FCASModel on historical data before scoring")
        if in_sample:
            self._velocity_events = defaultdict(deque)
        required = {"transaction_date", "transaction_amount", "customer_id"}
        missing = sorted(required - set(rows.columns))
        if missing:
            raise ValueError(f"FCAS rows missing columns: {missing}")
        if not rows.index.is_unique:
            raise ValueError("FCAS scoring requires a unique row index for safe score alignment")
        data = rows.copy()
        data["__date"] = pd.to_datetime(data["transaction_date"], errors="coerce")
        data["__amount"] = pd.to_numeric(data["transaction_amount"], errors="coerce")
        if data["__date"].isna().any():
            raise ValueError("FCAS scoring requires valid transaction dates")
        if not in_sample and self.history_end is not None and len(data) and data["__date"].min() < self.history_end:
            raise ValueError("FCAS evaluation must not precede the end of its training history")
        data["__tie"] = self._stable_tie_key(data)
        data["__ordinal"] = np.arange(len(data))
        ordered = data.sort_values(["__date", "__tie", "__ordinal"], kind="mergesort")
        records = []
        for original_index, row in ordered.iterrows():
            customer = _safe_customer(row["customer_id"])
            amount = row["__amount"]
            robust = robust_deviation(amount, self.global_amount_median, self.global_amount_mad, self.config.mad_scale)
            stats = self.peer_stats.get(customer) if customer is not None else None
            has_peer = bool(stats and stats[4] >= self.config.minimum_peer_observations)
            if customer is None:
                # A missing identity has no customer-peer evidence. Global
                # amount evidence remains represented by robust_amount only.
                peer_median, peer_mad, peer_hour, peer_vmad, peer_n = (0.0, 0.0, 12.0, 0.0, 0)
                peer = 0.0
            else:
                peer_median, peer_mad, peer_hour, peer_vmad, peer_n = stats or (
                    self.global_amount_median, self.global_amount_mad, 12.0, 0.0, 0
                )
                # Keep Phase 9B's global fallback for known but sparse groups.
                peer = robust_deviation(amount, peer_median, peer_mad, self.config.mad_scale) if has_peer else robust
            velocity_count = self._velocity(customer, row["__date"])
            baseline_velocity = 0.0 if not has_peer else max(0.0, peer_n / 24.0)
            velocity = float(np.clip(
                max(0.0, velocity_count - baseline_velocity) / max(6 * max(peer_vmad, 1.0), 1.0), 0.0, 1.0
            )) if customer is not None else 0.0
            hour = row["__date"].hour + row["__date"].minute / 60.0
            temporal = float(np.clip(_hour_distance(hour, peer_hour) / 12.0, 0.0, 1.0)) if has_peer else 0.0
            final = (
                self.config.robust_weight * robust
                + self.config.peer_weight * peer
                + self.config.velocity_weight * velocity
                + self.config.temporal_weight * temporal
            )
            records.append({
                "source_index": original_index,
                "fcas_score": round(float(np.clip(final, 0, 1)), 8),
                "fcas_robust_amount": round(robust, 8),
                "fcas_peer": round(peer, 8),
                "fcas_velocity": round(velocity, 8),
                "fcas_temporal": round(temporal, 8),
                "fcas_velocity_count": velocity_count,
                "fcas_peer_available": has_peer,
                "fcas_reason": self._reason(robust, peer, velocity, temporal, has_peer, customer is not None),
            })
        output = pd.DataFrame(records).set_index("source_index")
        return output.reindex(rows.index)

    @staticmethod
    def _reason(robust, peer, velocity, temporal, has_peer, customer_known=True):
        parts = []
        if robust >= .5:
            parts.append("robust amount deviation")
        if peer >= .5:
            if has_peer:
                parts.append("customer peer deviation")
            elif customer_known:
                parts.append("global fallback peer deviation")
        if velocity >= .5:
            parts.append("short-window velocity")
        if has_peer and temporal >= .5:
            parts.append("customer-time deviation")
        return "; ".join(parts) if parts else "no dominant component"

    def reset_stream(self):
        """Restart a score pass from a copy of the fitted training boundary."""
        self._velocity_events = defaultdict(
            deque,
            {customer: deque(events) for customer, events in self._training_velocity_seed.items()},
        )

    def threshold_for_budget(self, scores: pd.Series, budget: Optional[float] = None) -> float:
        budget = self.config.review_budget if budget is None else budget
        if not 0 < budget <= 1:
            raise ValueError("budget must be in (0, 1]")
        if len(scores) == 0:
            return 1.0
        k = max(1, int(math.ceil(len(scores) * budget)))
        return float(scores.sort_values(ascending=False, kind="mergesort").iloc[min(k - 1, len(scores) - 1)])

    @staticmethod
    def flag(scores: pd.Series, threshold: float) -> pd.Series:
        return scores.astype(float) >= float(threshold)
