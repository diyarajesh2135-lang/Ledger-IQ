"""
Financial transaction preprocessing.

Takes a raw, messy DataFrame (arbitrary column names/order, as exported by
different banks/accounting tools) and produces:
  1. A cleaned DataFrame with canonical column names, ready for downstream
     stages (classification, anomaly detection, analytics, etc.)
  2. A DataQualityReport describing what was found/fixed/dropped.

Design notes:
- Column matching is done via a synonym table + normalization, so this
  works with real-world bank statement headers ("Txn Date", "Value Date",
  "Narration", "Withdrawal Amt.", "Deposit Amt.", etc.) not just perfectly
  named columns.
- Nothing here is a placeholder: every rule is actually applied to the data.
"""
import re
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from app.models.schemas import ColumnMapping, DataQualityIssue, DataQualityReport
from app.logging_config import get_logger

logger = get_logger(__name__)

# Canonical field -> list of acceptable source-header synonyms (lower/underscored)
COLUMN_SYNONYMS: Dict[str, List[str]] = {
    "transaction_date": [
        "date", "txn_date", "transaction_date", "value_date", "posting_date",
        "trans_date", "booking_date",
    ],
    "description": [
        "description", "narration", "particulars", "details", "remarks",
        "transaction_details", "memo", "payee",
    ],
    "debit": ["debit", "withdrawal_amt", "withdrawal", "debit_amount", "dr_amount"],
    "credit": ["credit", "deposit_amt", "deposit", "credit_amount", "cr_amount"],
    "amount": ["amount", "txn_amount", "transaction_amount", "value"],
    "transaction_type": ["type", "transaction_type", "dr_cr", "cr_dr_indicator"],
    "category": ["category", "transaction_category", "expense_category"],
    "account": ["account", "account_number", "account_no", "acct_no"],
    "balance": ["balance", "closing_balance", "running_balance", "available_balance"],
    "reference_number": [
        "reference_number", "ref_no", "reference", "chq_ref_no", "cheque_no",
        "transaction_id", "txn_id",
    ],
    "currency": ["currency", "ccy"],
}


def _normalize(name: str) -> str:
    name = name.strip().lower()
    name = re.sub(r"[^a-z0-9]+", "_", name)
    return name.strip("_")


def _build_column_map(columns: List[str]) -> Tuple[Dict[str, str], List[ColumnMapping]]:
    """Return {canonical_field: actual_source_column} and a mapping report."""
    normalized_to_original = {_normalize(c): c for c in columns}
    resolved: Dict[str, str] = {}
    report: List[ColumnMapping] = []

    for canonical, synonyms in COLUMN_SYNONYMS.items():
        found_source: Optional[str] = None
        for syn in synonyms:
            if syn in normalized_to_original:
                found_source = normalized_to_original[syn]
                break
        if found_source:
            resolved[canonical] = found_source
        report.append(
            ColumnMapping(
                canonical_field=canonical,
                source_column=found_source,
                matched=found_source is not None,
            )
        )
    return resolved, report


def _parse_amount_series(series: pd.Series) -> pd.Series:
    """Parse a currency-ish column ('₹1,200.50', '(500.00)', '1200') to float."""
    def parse_one(val) -> float:
        if pd.isna(val):
            return np.nan
        s = str(val).strip()
        if s == "":
            return np.nan
        negative = s.startswith("(") and s.endswith(")")
        s = s.strip("()")
        s = re.sub(r"[^\d.\-]", "", s)
        if s in ("", "-", "."):
            return np.nan
        try:
            value = float(s)
        except ValueError:
            return np.nan
        return -abs(value) if negative else value

    return series.apply(parse_one)


def preprocess_transactions(
    df: pd.DataFrame, default_currency: str = "INR"
) -> Tuple[pd.DataFrame, DataQualityReport]:
    """
    Clean a raw transactions DataFrame into the canonical schema used by
    every later stage (classification, anomaly detection, analytics, ...).
    """
    total_rows_received = len(df)
    issues: List[DataQualityIssue] = []

    df = df.copy()
    df.columns = [str(c) for c in df.columns]
    col_map, mapping_report = _build_column_map(list(df.columns))

    clean = pd.DataFrame(index=df.index)

    # --- Date --------------------------------------------------------------
    rows_missing_date = 0
    rows_unparseable_date = 0
    if "transaction_date" in col_map:
        raw_dates = df[col_map["transaction_date"]]
        parsed_dates = pd.to_datetime(raw_dates, errors="coerce", dayfirst=True)
        rows_missing_date = int(raw_dates.isna().sum())
        rows_unparseable_date = int(parsed_dates.isna().sum() - raw_dates.isna().sum())
        clean["transaction_date"] = parsed_dates
    else:
        clean["transaction_date"] = pd.NaT
        issues.append(
            DataQualityIssue(
                issue_type="missing_column",
                description="No recognizable transaction date column found.",
                affected_rows=total_rows_received,
            )
        )

    # --- Description ---------------------------------------------------------
    if "description" in col_map:
        clean["description"] = df[col_map["description"]].fillna("").astype(str).str.strip()
    else:
        clean["description"] = ""
        issues.append(
            DataQualityIssue(
                issue_type="missing_column",
                description="No recognizable description/narration column found.",
                affected_rows=total_rows_received,
            )
        )

    # --- Amount & transaction type -----------------------------------------
    # Two supported input shapes: (a) single signed 'amount' column, or
    # (b) separate 'debit'/'credit' columns (common in bank statements).
    if "debit" in col_map or "credit" in col_map:
        debit = _parse_amount_series(df[col_map["debit"]]) if "debit" in col_map else pd.Series(np.nan, index=df.index)
        credit = _parse_amount_series(df[col_map["credit"]]) if "credit" in col_map else pd.Series(np.nan, index=df.index)
        debit = debit.fillna(0.0)
        credit = credit.fillna(0.0)
        amount = credit - debit
        txn_type = np.where(credit > 0, "credit", np.where(debit > 0, "debit", "unknown"))
        clean["amount"] = amount
        clean["transaction_type"] = txn_type
    elif "amount" in col_map:
        amount = _parse_amount_series(df[col_map["amount"]])
        clean["amount"] = amount
        if "transaction_type" in col_map:
            raw_type = df[col_map["transaction_type"]].astype(str).str.strip().str.lower()
            clean["transaction_type"] = raw_type.map(
                lambda v: "credit" if v.startswith("cr") or "credit" in v
                else ("debit" if v.startswith("dr") or "debit" in v else "unknown")
            )
        else:
            clean["transaction_type"] = np.where(
                amount > 0, "credit", np.where(amount < 0, "debit", "unknown")
            )
    else:
        clean["amount"] = np.nan
        clean["transaction_type"] = "unknown"
        issues.append(
            DataQualityIssue(
                issue_type="missing_column",
                description="No recognizable amount/debit/credit column found. "
                            "Cannot compute financial values.",
                affected_rows=total_rows_received,
            )
        )

    rows_missing_amount = int(clean["amount"].isna().sum())

    # --- Optional fields -----------------------------------------------------
    clean["category"] = (
        df[col_map["category"]].astype(str).str.strip() if "category" in col_map else None
    )
    clean["account"] = (
        df[col_map["account"]].astype(str).str.strip() if "account" in col_map else None
    )
    clean["balance"] = (
        _parse_amount_series(df[col_map["balance"]]) if "balance" in col_map else np.nan
    )
    clean["reference_number"] = (
        df[col_map["reference_number"]].astype(str).str.strip()
        if "reference_number" in col_map else None
    )
    clean["currency"] = (
        df[col_map["currency"]].astype(str).str.strip()
        if "currency" in col_map else default_currency
    )

    # --- Drop fully-unusable rows (no date AND no amount) ---------------------
    before_drop = len(clean)
    unusable_mask = clean["transaction_date"].isna() & clean["amount"].isna()
    if unusable_mask.any():
        issues.append(
            DataQualityIssue(
                issue_type="unusable_row",
                description="Rows with neither a parseable date nor a parseable "
                            "amount were dropped (cannot be analyzed).",
                affected_rows=int(unusable_mask.sum()),
            )
        )
    clean = clean[~unusable_mask].reset_index(drop=True)

    # --- Possible duplicates: reported, never dropped --------------------------
    # Identical rows can be legitimate (two equal payments on one day), so they
    # are kept and left to the audit's duplicate rules and a human decision.
    dup_subset = [c for c in ["transaction_date", "description", "amount", "reference_number"] if c in clean.columns]
    duplicate_mask = clean.duplicated(subset=dup_subset, keep=False) if dup_subset else pd.Series(False, index=clean.index)
    possible_duplicates = int(duplicate_mask.sum())
    if possible_duplicates:
        issues.append(
            DataQualityIssue(
                issue_type="possible_duplicate",
                description="Rows with the same date, description, amount and reference were kept and will be flagged for review.",
                affected_rows=possible_duplicates,
            )
        )
    duplicate_rows_removed = 0

    # --- Derived fields ----------------------------------------------------
    clean.insert(0, "row_id", range(1, len(clean) + 1))
    clean["year"] = clean["transaction_date"].dt.year
    clean["month"] = clean["transaction_date"].dt.month
    clean["day_of_week"] = clean["transaction_date"].dt.day_name()
    clean["is_weekend"] = clean["transaction_date"].dt.dayofweek.isin([5, 6])

    unusable_dropped = total_rows_received - before_drop
    logger.info(
        "Preprocessing complete: %d -> %d rows (%d unusable dropped, %d duplicates removed)",
        total_rows_received, len(clean), unusable_dropped, duplicate_rows_removed,
    )

    report = DataQualityReport(
        total_rows_received=total_rows_received,
        total_rows_after_cleaning=len(clean),
        duplicate_rows_removed=duplicate_rows_removed,
        rows_with_missing_amount=rows_missing_amount,
        rows_with_missing_date=rows_missing_date,
        rows_with_unparseable_date=max(rows_unparseable_date, 0),
        column_mappings=mapping_report,
        issues=issues,
    )
    return clean, report
