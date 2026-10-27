"""FCAS (Financial Contextual Anomaly Score) applied to a bank statement.

The scoring model is the Phase 9B implementation in experiments/fcas/scorer.py (specification:
docs/phase9b/FCAS_ALGORITHM_SPECIFICATION.md), used unchanged apart from its opt-in in-sample
mode. Per transaction:

    FCAS = 0.40·A + 0.30·P + 0.20·V + 0.10·T,  each component clipped to [0, 1]
    A  robust amount deviation  |x − median| / (6·MAD) over the statement (same direction)
    P  peer deviation           the same, against the payee's / payer's own history
                                (needs ≥ MIN_PEER rows; otherwise the global value A is reused)
    V  velocity                 extra payments to the same party within the window
    T  time-of-day deviation    0 for statements: they carry dates, not times

What this module adds for statements (adaptations, stated as provisional choices):
  * peer = counterparty column when present, else a normalised description ("Payment to
    Bright Supplies" → "bright supplies"); payments and receipts are scored separately;
  * velocity window 7 days (statements are daily, the experiment used 1 hour on timestamps);
  * a row is reported only if FCAS ≥ MIN_SCORE **and** it is in the top REVIEW_BUDGET of its
    direction (review prioritisation; not a fraud label or probability).
"""
from __future__ import annotations

import math
import re
from typing import Any, Dict

import pandas as pd

from experiments.fcas.scorer import FCASConfig, FCASModel

MIN_ROWS = 10           # per direction, as for Isolation Forest (anomaly_detection.MIN_ROWS_FOR_ISOLATION_FOREST)
MIN_PEER = 3            # statement periods are short; the UCI experiment used 5
VELOCITY_DAYS = 7
MIN_SCORE = 0.50        # provisional: half the maximum score
REVIEW_BUDGET = 0.05    # provisional: at most the top 5% of each direction
CONFIG = FCASConfig(velocity_window_hours=24 * VELOCITY_DAYS, minimum_peer_observations=MIN_PEER, review_budget=REVIEW_BUDGET)

_NOISE = re.compile(r"\b(payment|paid|to|from|by|transfer|trf|neft|rtgs|imps|upi|ach|ecs|chq|cheque|ref|utr|client|receipt|invoice|inv|bill|towards|for|ltd|pvt|private|limited|the|and)\b")


def _text(value: Any) -> str:
    """Missing values (None, NaN, '', 'nan') are empty: a NaN counterparty must not become the peer 'nan'."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return ""
    text = str(value).strip()
    return "" if text.lower() in ("nan", "none", "<na>", "null") else text


def peer_key(description: Any, counterparty: Any = None) -> str:
    text = _text(counterparty) or _text(description)
    text = re.sub(r"[^a-z ]+", " ", text.lower())
    text = " ".join(_NOISE.sub(" ", text).split())
    return " ".join(text.split()[:3]) or "unknown"


def score_statement(rows: pd.DataFrame) -> pd.DataFrame:
    """FCAS columns for each row of a statement (index preserved). Rows of a direction with fewer
    than MIN_ROWS transactions, or without a valid date or amount, get no score (NaN)."""
    out = pd.DataFrame(index=rows.index, columns=["fcas_score", "fcas_robust_amount", "fcas_peer", "fcas_velocity", "fcas_temporal",
                                                  "fcas_velocity_count", "fcas_peer_available", "fcas_reason", "fcas_peer_key",
                                                  "fcas_peer_n", "fcas_peer_median", "fcas_flagged"], dtype=object)
    if rows.empty:
        return out
    amounts = pd.to_numeric(rows["amount"], errors="coerce")
    dates = pd.to_datetime(rows.get("transaction_date"), errors="coerce")
    counterparty = rows["counterparty"] if "counterparty" in rows.columns else pd.Series([None] * len(rows), index=rows.index)
    base = pd.DataFrame({
        "transaction_date": dates,
        "transaction_amount": amounts.abs(),
        "customer_id": [peer_key(d, c) for d, c in zip(rows.get("description", pd.Series("", index=rows.index)), counterparty)],
        "direction": amounts.map(lambda a: "out" if a < 0 else "in"),
    }, index=rows.index)
    valid = base["transaction_date"].notna() & base["transaction_amount"].map(lambda v: v is not None and math.isfinite(v))
    for _, part in base[valid].groupby("direction", sort=True):
        if len(part) < MIN_ROWS:
            continue
        model = FCASModel(CONFIG).fit(part)
        scored = model.score(part, in_sample=True)
        k = max(1, math.ceil(len(scored) * REVIEW_BUDGET))
        cutoff = float(scored["fcas_score"].sort_values(ascending=False, kind="mergesort").iloc[k - 1])
        peer_n = part.groupby("customer_id")["transaction_amount"].transform("size")
        peer_median = part.groupby("customer_id")["transaction_amount"].transform("median")
        for idx in scored.index:
            s = scored.loc[idx]
            out.loc[idx] = [float(s["fcas_score"]), float(s["fcas_robust_amount"]), float(s["fcas_peer"]), float(s["fcas_velocity"]),
                            float(s["fcas_temporal"]), int(s["fcas_velocity_count"]), bool(s["fcas_peer_available"]), s["fcas_reason"],
                            part.at[idx, "customer_id"], int(peer_n.at[idx]), float(peer_median.at[idx]),
                            bool(s["fcas_score"] >= MIN_SCORE and s["fcas_score"] >= cutoff)]
    return out


def describe(row: Dict[str, Any]) -> str:
    """Plain-language reason for an accountant, from the dominant components."""
    parts = []
    if row["fcas_peer_available"] and row["fcas_peer"] >= 0.5:
        parts.append(f"far from what is usually paid to this party (typical ≈ ₹{row['fcas_peer_median']:,.0f} over {row['fcas_peer_n']} payments)")
    if row["fcas_robust_amount"] >= 0.5:
        parts.append("unusually large compared with the account's typical amount")
    if row["fcas_velocity"] >= 0.5:
        parts.append(f"{row['fcas_velocity_count']} other payments to the same party in the previous {VELOCITY_DAYS} days")
    if not parts:
        parts.append("several moderate signals together (amount, party history, frequency)")
    return "; ".join(parts)
