"""MIS figures for one audit's transactions: monthly cash flow, balance trend, spend by ledger, top parties.

Every figure is computed from imported transactions (and the ledger mapping); nothing is estimated.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from typing import Any, Dict, List

from app.ledger.mapping import mapped_rows


def build(settings, org: str, dataset_id: str, period) -> Dict[str, Any]:
    rows = [r for r in mapped_rows(settings, org, dataset_id, period) if r["in_period"]]
    months: Dict[str, Dict[str, float]] = defaultdict(lambda: {"in": 0.0, "out": 0.0})
    weeks: Dict[str, Dict[str, float]] = defaultdict(lambda: {"in": 0.0, "out": 0.0})
    spend: Dict[str, Dict[str, Any]] = {}
    customers: Dict[str, float] = defaultdict(float)
    vendors: Dict[str, float] = defaultdict(float)
    for r in rows:
        if not r["date"]:
            continue
        d = date.fromisoformat(r["date"])
        for m in (months[r["date"][:7]], weeks[(d - timedelta(days=d.weekday())).isoformat()]):
            if r["amount"] >= 0:
                m["in"] += r["amount"]
            else:
                m["out"] += -r["amount"]
        if r["group"] in ("Bank Accounts", "Cash-in-Hand"):
            continue  # own-account transfers are not income or spend
        if r["amount"] < 0:
            e = spend.setdefault(r["ledger"], {"ledger": r["ledger"], "group": r["group"], "amount": 0.0, "count": 0})
            e["amount"] += -r["amount"]
            e["count"] += 1
            if r["group"] == "Sundry Creditors":
                vendors[r["ledger"]] += -r["amount"]
        elif r["group"] == "Sundry Debtors":
            customers[r["ledger"]] += r["amount"]

    # balance trend: the statement's own running balance, last value per day
    with_balance = {}
    from app.db import connect
    with connect(settings) as conn:
        for b in conn.execute("SELECT txn_date, balance FROM transactions WHERE organization_id = ? AND dataset_id = ? AND balance IS NOT NULL "
                              "ORDER BY txn_date, row_id", (org, dataset_id)).fetchall():
            if b["txn_date"] and (not period[0] or b["txn_date"] >= period[0]) and (not period[1] or b["txn_date"] <= period[1]):
                with_balance[b["txn_date"]] = float(b["balance"])

    total_in = sum(m["in"] for m in months.values())
    total_out = sum(m["out"] for m in months.values())
    transfers_in = sum(r["amount"] for r in rows if r["amount"] > 0 and r["group"] in ("Bank Accounts", "Cash-in-Hand"))
    operating_out = sum(e["amount"] for e in spend.values() if e["group"] in ("Indirect Expenses", "Direct Expenses"))
    days = _span_days(rows)
    burn = operating_out / days * 30 if operating_out else 0.0
    closing = list(with_balance.values())[-1] if with_balance else None
    top = lambda d: [{"name": k, "amount": round(v, 2)} for k, v in sorted(d.items(), key=lambda kv: -kv[1])[:6]]  # noqa: E731
    return {
        "totals": {"in": round(total_in, 2), "out": round(total_out, 2), "net": round(total_in - total_out, 2), "transfers_in": round(transfers_in, 2),
                   "operating_expenses": round(operating_out, 2), "monthly_operating_burn": round(burn, 2), "closing_balance": closing,
                   "runway_months": round(closing / burn, 1) if closing and burn else None, "transactions": len(rows)},
        "monthly": [{"month": k, "in": round(v["in"], 2), "out": round(v["out"], 2), "net": round(v["in"] - v["out"], 2)} for k, v in sorted(months.items())],
        "weekly": [{"week": k, "in": round(v["in"], 2), "out": round(v["out"], 2), "net": round(v["in"] - v["out"], 2)} for k, v in sorted(weeks.items())],
        "balance": [{"date": k, "balance": v} for k, v in with_balance.items()],
        "spend_by_ledger": sorted(({**e, "amount": round(e["amount"], 2)} for e in spend.values()), key=lambda e: -e["amount"])[:8],
        "top_customers": top(customers), "top_vendors": top(vendors),
        "notes": ["Receipts and payments come from the bank statement; outstanding receivables and payables need invoices or a ledger export.",
                  "Own-account transfers (Bank Accounts group) are excluded from spend and customer totals.",
                  "Runway = closing balance ÷ average monthly operating expenses (Indirect/Direct Expenses) in this period."],
    }


def _span_days(rows: List[Dict[str, Any]]) -> int:
    from datetime import date
    ds = sorted(r["date"] for r in rows if r["date"])
    return (date.fromisoformat(ds[-1]) - date.fromisoformat(ds[0])).days + 1 if ds else 1
