"""
Financial risk assessment.

Derives a transparent 0-100 risk score from the *actual* computed analytics
and anomaly detection results for the uploaded dataset — never a fixed or
random number. Each contributing factor is scored independently and capped,
then summed and clamped to [0, 100], so the score is auditable: every point
traces back to a specific, named condition found in the data.
"""
from typing import Any, Dict, List

import pandas as pd

from app.logging_config import get_logger

logger = get_logger(__name__)


# Thresholds shared with the audit rules (app/audit/rules.py).
THIN_MARGIN_RATIO = 0.85
OPEX_RATIO = 0.5
HIGH_LEVEL_SCORE = 65
MEDIUM_LEVEL_SCORE = 35


def _level_from_score(score: float) -> str:
    if score >= HIGH_LEVEL_SCORE:
        return "HIGH"
    if score >= MEDIUM_LEVEL_SCORE:
        return "MEDIUM"
    return "LOW"


def assess_risk(df: pd.DataFrame, analytics: Dict[str, Any]) -> Dict[str, Any]:
    factors: List[Dict[str, Any]] = []
    score = 0.0

    total_inflow = analytics.get("total_inflow", 0.0)
    total_outflow = analytics.get("total_outflow", 0.0)  # negative
    net_cash_flow = analytics.get("net_cash_flow", 0.0)
    total_txns = analytics.get("total_transactions", 0)

    # --- Factor 1: Negative / weak net cash flow --------------------------
    if total_inflow > 0 or total_outflow < 0:
        outflow_ratio = abs(total_outflow) / total_inflow if total_inflow > 0 else float("inf")
        if net_cash_flow < 0:
            points = 30 if outflow_ratio == float("inf") else min(30, 15 + 15 * min(outflow_ratio - 1, 1))
            score += points
            factors.append({
                "factor": "Negative net cash flow",
                "points": round(points, 1),
                "detail": f"Net cash flow is {net_cash_flow:,.2f} "
                          f"(outflow is {outflow_ratio:.2f}x inflow)." if outflow_ratio != float("inf")
                          else f"Net cash flow is {net_cash_flow:,.2f} with no recorded inflow.",
            })
        elif total_inflow > 0 and outflow_ratio > THIN_MARGIN_RATIO:
            points = 12
            score += points
            factors.append({
                "factor": "Thin cash flow margin",
                "points": points,
                "detail": f"Outflow is {outflow_ratio:.0%} of inflow — a thin operating margin.",
            })

    # --- Factor 2: High operating expense concentration ---------------------
    opex = analytics.get("operating_expense_total", 0.0)
    if total_inflow > 0 and opex > 0:
        opex_ratio = opex / total_inflow
        if opex_ratio > OPEX_RATIO:
            points = min(20, 10 + 20 * min(opex_ratio - 0.5, 1))
            score += points
            factors.append({
                "factor": "High operating expense ratio",
                "points": round(points, 1),
                "detail": f"Operating expenses are {opex_ratio:.0%} of total inflow.",
            })

    # --- Factor 3: Anomaly frequency & severity ------------------------------
    if "is_anomaly" in df.columns and total_txns > 0:
        anomaly_count = int(df["is_anomaly"].sum())
        anomaly_ratio = anomaly_count / total_txns
        if anomaly_count > 0:
            avg_severity = float(df.loc[df["is_anomaly"], "anomaly_score"].mean()) if "anomaly_score" in df.columns else 0.5
            points = min(30, (anomaly_ratio * 100) * 0.6 + avg_severity * 10)
            score += points
            factors.append({
                "factor": "Anomalous transactions detected",
                "points": round(points, 1),
                "detail": f"{anomaly_count} of {total_txns} transactions "
                          f"({anomaly_ratio:.1%}) flagged as anomalous "
                          f"(avg. severity {avg_severity:.2f}).",
            })

    # --- Factor 4: Unusually large individual transactions -----------------
    amount = df["amount"].abs() if "amount" in df.columns and not df.empty else pd.Series(dtype=float)
    if not amount.empty:
        median_amt = amount.median()
        large_txns = amount[amount >= 10 * median_amt] if median_amt > 0 else pd.Series(dtype=float)
        if len(large_txns) > 0:
            points = min(15, len(large_txns) * 3)
            score += points
            factors.append({
                "factor": "Unusually large transactions present",
                "points": round(points, 1),
                "detail": f"{len(large_txns)} transaction(s) are at least 10x the median "
                          f"transaction size ({median_amt:,.2f}).",
            })

    # --- Factor 5: Transaction concentration (single category dominance) ---
    breakdown = analytics.get("income_expense_breakdown", {})
    if breakdown and total_txns > 0:
        max_cat, max_stats = max(breakdown.items(), key=lambda kv: abs(kv[1]["total_amount"]))
        total_abs = sum(abs(v["total_amount"]) for v in breakdown.values()) or 1.0
        concentration = abs(max_stats["total_amount"]) / total_abs
        if concentration > 0.6 and len(breakdown) > 1:
            points = min(10, (concentration - 0.6) * 25)
            if points > 0.5:
                score += points
                factors.append({
                    "factor": "Category concentration risk",
                    "points": round(points, 1),
                    "detail": f"'{max_cat}' accounts for {concentration:.0%} of total "
                              f"transaction value — limited diversification.",
                })

    score = round(min(100.0, max(0.0, score)), 1)
    level = _level_from_score(score)

    if not factors:
        explanation = "No significant risk factors were detected in the current dataset."
    else:
        top = sorted(factors, key=lambda f: f["points"], reverse=True)[:3]
        explanation = "Primary contributors: " + "; ".join(f"{f['factor']} (+{f['points']} pts)" for f in top) + "."

    return {
        "risk_score": score,
        "risk_level": level,
        "contributing_factors": factors,
        "explanation": explanation,
    }
