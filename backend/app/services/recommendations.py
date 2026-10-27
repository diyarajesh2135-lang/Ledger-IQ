"""
Chartered Accountant recommendation engine.

Turns the actual classification, anomaly, analytics, and risk-assessment
findings for THIS dataset into concrete, prioritized action items. Every
recommendation below is conditionally triggered — if the corresponding
finding is absent, the recommendation is not generated, so results differ
across datasets.
"""
from typing import Any, Dict, List

import pandas as pd

from app.logging_config import get_logger

logger = get_logger(__name__)

_PRIORITY_ORDER = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}


def generate_recommendations(
    df: pd.DataFrame,
    analytics: Dict[str, Any],
    risk: Dict[str, Any],
) -> List[Dict[str, Any]]:
    recs: List[Dict[str, Any]] = []

    # --- Anomalies -> review unusually large / unusual transactions --------
    if "is_anomaly" in df.columns:
        anomalies = df[df["is_anomaly"]]
        if len(anomalies) > 0:
            top_examples = (
                anomalies.reindex(anomalies["anomaly_score"].sort_values(ascending=False).index)
                .head(3)
            )
            examples = [
                f"{row.get('description', 'N/A')} ({row.get('amount'):,.2f})"
                for _, row in top_examples.iterrows()
            ]
            recs.append({
                "priority": "HIGH" if len(anomalies) >= max(3, 0.05 * len(df)) else "MEDIUM",
                "issue": f"{len(anomalies)} transaction(s) flagged as statistically or "
                         f"behaviorally anomalous.",
                "recommendation": "Review the flagged transactions individually, verify "
                                   "supporting documentation (invoices/approvals), and confirm "
                                   "they are legitimate business transactions.",
                "reason": "Anomaly detection (Isolation Forest + statistical rules) identified "
                          f"outliers; examples: {', '.join(examples)}." if examples else
                          "Anomaly detection identified statistical outliers in this dataset.",
            })

    # --- Large transactions -> vendor / invoice verification ---------------
    amount = df["amount"].abs() if "amount" in df.columns and not df.empty else pd.Series(dtype=float)
    if not amount.empty:
        median_amt = amount.median()
        large_mask = amount >= 10 * median_amt if median_amt > 0 else pd.Series(False, index=df.index)
        large_txns = df[large_mask]
        if len(large_txns) > 0:
            recs.append({
                "priority": "HIGH",
                "issue": f"{len(large_txns)} transaction(s) are at least 10x the dataset's "
                         f"median transaction size ({median_amt:,.2f}).",
                "recommendation": "Independently verify invoices, purchase orders, and "
                                   "approval trails for these large-value transactions before "
                                   "finalizing accounts.",
                "reason": "Large-value transactions carry disproportionate audit risk and "
                          "misstatement impact relative to typical transaction size.",
            })

    # --- Vendor Payment category -> verify vendor payments ------------------
    if "predicted_category" in df.columns:
        vendor_txns = df[df["predicted_category"] == "Vendor Payment"]
        if len(vendor_txns) > 0:
            total_vendor = float(vendor_txns["amount"].sum())
            recs.append({
                "priority": "MEDIUM",
                "issue": f"{len(vendor_txns)} vendor payment(s) totalling "
                         f"{abs(total_vendor):,.2f} were identified.",
                "recommendation": "Reconcile vendor payments against purchase orders and "
                                   "GST-compliant invoices; confirm vendor bank details "
                                   "against approved vendor master records.",
                "reason": "Vendor payments are a common vector for both genuine errors and "
                          "fraud (e.g. fictitious vendors, duplicate payments).",
            })

    # --- Tax category -> review tax-related transactions --------------------
    if "predicted_category" in df.columns:
        tax_txns = df[df["predicted_category"] == "Tax"]
        if len(tax_txns) > 0:
            total_tax = float(tax_txns["amount"].sum())
            recs.append({
                "priority": "MEDIUM",
                "issue": f"{len(tax_txns)} tax-related transaction(s) totalling "
                         f"{abs(total_tax):,.2f} were identified (GST/TDS/other).",
                "recommendation": "Cross-check tax payments against filed returns (GSTR/TDS "
                                   "returns) and statutory due dates to confirm timely, "
                                   "accurate compliance.",
                "reason": "Tax transactions require reconciliation with statutory filings to "
                          "avoid interest/penalty exposure.",
            })

    # --- Negative / weak cash flow -> monitor burn --------------------------
    net_cash_flow = analytics.get("net_cash_flow", 0.0)
    total_inflow = analytics.get("total_inflow", 0.0)
    total_outflow = analytics.get("total_outflow", 0.0)
    if net_cash_flow < 0:
        recs.append({
            "priority": "HIGH",
            "issue": f"Net cash flow is negative ({net_cash_flow:,.2f}) over the period "
                     f"covered by this dataset.",
            "recommendation": "Monitor cash burn closely, build/update a rolling cash-flow "
                               "forecast, and identify discretionary expenses that can be "
                               "deferred or reduced.",
            "reason": f"Total inflow {total_inflow:,.2f} is less than total outflow "
                      f"{abs(total_outflow):,.2f} for the analyzed period.",
        })

    # --- High operating expense ratio -> reduce discretionary expenses ------
    opex = analytics.get("operating_expense_total", 0.0)
    if total_inflow > 0 and opex > 0 and (opex / total_inflow) > 0.5:
        recs.append({
            "priority": "MEDIUM",
            "issue": f"Operating expenses ({opex:,.2f}) represent "
                     f"{opex / total_inflow:.0%} of total inflow.",
            "recommendation": "Review discretionary operating expense lines (software "
                               "subscriptions, marketing spend, travel) for consolidation "
                               "or reduction opportunities.",
            "reason": "A high operating-expense-to-revenue ratio compresses margins and "
                      "increases sensitivity to revenue shortfalls.",
        })

    # --- Always-applicable baseline recommendation ---------------------------
    if len(df) > 0:
        recs.append({
            "priority": "LOW",
            "issue": "Standard periodic bank reconciliation has not been independently "
                     "confirmed from this dataset alone.",
            "recommendation": "Perform a bank reconciliation statement (BRS) against bank "
                               "statements to confirm closing balances and identify any "
                               "unpresented cheques or uncredited deposits.",
            "reason": "Routine reconciliation is a baseline control regardless of specific "
                      "findings above.",
        })

    recs.sort(key=lambda r: _PRIORITY_ORDER.get(r["priority"], 3))
    return recs
