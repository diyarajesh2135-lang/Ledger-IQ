"""
Financial analytics: real, dataset-derived summary metrics.

Every value here is computed directly from the (preprocessed, classified)
transaction DataFrame — nothing is hardcoded, so results change whenever
the uploaded dataset changes.
"""
from typing import Any, Dict, List

import pandas as pd

from app.logging_config import get_logger

logger = get_logger(__name__)


def compute_analytics(df: pd.DataFrame) -> Dict[str, Any]:
    if df.empty:
        return {
            "total_transactions": 0,
            "total_inflow": 0.0,
            "total_outflow": 0.0,
            "net_cash_flow": 0.0,
            "average_transaction_value": 0.0,
            "largest_inflow": None,
            "largest_outflow": None,
            "income_expense_breakdown": {},
            "monthly_trend": [],
            "operating_expense_total": 0.0,
        }

    amount = df["amount"].astype(float)
    inflow = amount[amount > 0]
    outflow = amount[amount < 0]

    total_inflow = round(float(inflow.sum()), 2)
    total_outflow = round(float(outflow.sum()), 2)  # negative number
    net_cash_flow = round(total_inflow + total_outflow, 2)

    largest_inflow_row = None
    if not inflow.empty:
        idx = inflow.idxmax()
        largest_inflow_row = _row_summary(df.loc[idx])

    largest_outflow_row = None
    if not outflow.empty:
        idx = outflow.idxmin()
        largest_outflow_row = _row_summary(df.loc[idx])

    breakdown: Dict[str, Dict[str, float]] = {}
    if "predicted_category" in df.columns:
        grouped = df.groupby("predicted_category")["amount"].agg(["count", "sum"])
        for cat, row in grouped.iterrows():
            breakdown[str(cat)] = {
                "count": int(row["count"]),
                "total_amount": round(float(row["sum"]), 2),
            }

    operating_expense_total = round(
        float(-df.loc[df.get("predicted_category") == "Operating Expense", "amount"].sum())
        if "predicted_category" in df.columns else 0.0,
        2,
    )

    monthly_trend = _monthly_trend(df)

    return {
        "total_transactions": int(len(df)),
        "total_inflow": total_inflow,
        "total_outflow": total_outflow,
        "net_cash_flow": net_cash_flow,
        "average_transaction_value": round(float(amount.mean()), 2),
        "largest_inflow": largest_inflow_row,
        "largest_outflow": largest_outflow_row,
        "income_expense_breakdown": breakdown,
        "monthly_trend": monthly_trend,
        "operating_expense_total": operating_expense_total,
    }


def _row_summary(row: pd.Series) -> Dict[str, Any]:
    date_val = row.get("transaction_date")
    date_str = None
    if pd.notna(date_val):
        date_str = pd.Timestamp(date_val).strftime("%Y-%m-%d")
    return {
        "row_id": int(row.get("row_id")) if pd.notna(row.get("row_id")) else None,
        "description": str(row.get("description", "")),
        "amount": round(float(row.get("amount", 0.0)), 2),
        "transaction_date": date_str,
        "category": row.get("predicted_category"),
    }


def _monthly_trend(df: pd.DataFrame) -> List[Dict[str, Any]]:
    dates = pd.to_datetime(df.get("transaction_date"), errors="coerce")
    if dates.isna().all():
        return []

    working = pd.DataFrame({
        "period": dates.dt.to_period("M"),
        "amount": df["amount"].astype(float),
    }).dropna(subset=["period"])

    if working.empty:
        return []

    grouped = working.groupby("period")["amount"].agg(
        inflow=lambda s: round(float(s[s > 0].sum()), 2),
        outflow=lambda s: round(float(s[s < 0].sum()), 2),
        net=lambda s: round(float(s.sum()), 2),
        transaction_count=lambda s: int(s.count()),
    )
    grouped = grouped.sort_index()

    return [
        {
            "month": str(period),
            "inflow": row["inflow"],
            "outflow": row["outflow"],
            "net": row["net"],
            "transaction_count": row["transaction_count"],
        }
        for period, row in grouped.iterrows()
    ]
