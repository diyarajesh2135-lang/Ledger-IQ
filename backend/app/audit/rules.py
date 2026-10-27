"""Deterministic audit rules.

Every finding produced here is reproducible from the input data and the
thresholds below. Severity is assigned by the rule, never by a model.

Severity meanings (shown to users):
  HIGH    — resolve before relying on these books (sign-off, filing, lending).
  MEDIUM  — review and document an explanation.
  LOW     — informational; review if time allows.

Status meanings:
  confirmed       — a calculated fact (e.g. net cash flow is negative).
  needs_review    — the condition holds, but whether it is a problem needs a person.
  inconclusive    — the data was insufficient to evaluate the rule fully.
  not_applicable  — evaluated and judged out of scope (e.g. by AI policy scoping).

Confidence describes how strongly the evidence supports the stated observation:
  high   — exact calculation against a documented threshold.
  medium — text or pattern match that a person should confirm.
  low    — statistical model signal with no explicit rule behind it.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Dict, Iterable, List, Optional, Tuple

import numpy as np
import pandas as pd

from app.models.invoice_schemas import InvoiceData
from app.services import anomaly_detection, risk_assessment
from app.services.invoice_duplicate_service import detect_duplicate
from app.services.invoice_reconciliation_service import reconcile_invoice

SEVERITY_ORDER = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
SEVERITY_MEANING = {
    "HIGH": "Resolve before relying on these books.",
    "MEDIUM": "Review and record an explanation.",
    "LOW": "Informational — review if time allows.",
}

# Thresholds (part of RULESET_VERSION).
CONFIG: Dict[str, Any] = {
    "txn_median_multiple": anomaly_detection.MEDIAN_MULTIPLE_THRESHOLD,
    "txn_median_multiple_high": 10.0,
    "txn_min_amount": anomaly_detection.MEDIAN_MULTIPLE_MIN_AMOUNT,
    "txn_sigma": anomaly_detection.SIGMA_THRESHOLD,
    "txn_category_z": anomaly_detection.CATEGORY_Z_THRESHOLD,
    "dup_min_amount": 1_000.0,
    "dup_window_days": 7,
    "cf_thin_margin_ratio": risk_assessment.THIN_MARGIN_RATIO,
    "cf_opex_ratio": risk_assessment.OPEX_RATIO,
    "invoice_period_slack_days": 31,
    "max_listed_transactions": 50,
    "policy_excluded_categories": ["Payroll", "Tax", "Transfer", "Revenue"],
}



def merged(cfg: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Static thresholds overlaid with an audit's configurable ones."""
    out = dict(CONFIG)
    if cfg:
        out.update({k: v for k, v in cfg.items() if k in out})
        out["txn_median_multiple_high"] = max(CONFIG["txn_median_multiple_high"], 2 * out["txn_median_multiple"])
    return out


def audit_rule_config(audit_config: Dict[str, Any]) -> Dict[str, Any]:
    """Translate an audit's settings (workspace.CONFIG_DEFAULTS keys) into rule thresholds."""
    return {
        "txn_median_multiple": float(audit_config["large_multiple"]),
        "txn_min_amount": float(audit_config["large_min_amount"]),
        "dup_window_days": int(audit_config["duplicate_window_days"]),
        "dup_min_amount": float(audit_config["duplicate_min_amount"]),
    }


RULES: Dict[str, Dict[str, str]] = {
    "R-TXN-01": {"name": "Large relative to typical activity", "group": "Unusual transactions",
                 "purpose": "Surface receipts or payments far larger than the account's normal activity.",
                 "inputs": "Transaction amounts and directions.",
                 "criterion": "Amount is at least N× the median of the same direction (receipts vs payments) and above a minimum amount (defaults 5× and ₹10,000; set per audit). HIGH at 2N× (min 10×), otherwise MEDIUM.",
                 "limitations": "Large is not wrong: capital injections, annual payments and loan drawdowns are legitimately large."},
    "R-TXN-02": {"name": "Unusual for its category", "group": "Unusual transactions",
                 "purpose": "Spot amounts that are out of line with other transactions of the same kind.",
                 "inputs": "Amounts and the category assigned by the classifier.",
                 "criterion": "Amount is 3 or more standard deviations from the average for its category. MEDIUM.",
                 "limitations": "Depends on automatic category labels; small categories give unstable averages."},
    "R-TXN-03": {"name": "Extreme amount", "group": "Unusual transactions",
                 "purpose": "Flag statistical outliers among all receipts or all payments.",
                 "inputs": "Transaction amounts and directions.",
                 "criterion": "Amount is 3 or more standard deviations from the average receipt or payment. MEDIUM.",
                 "limitations": "Sensitive to skewed data; read together with R-TXN-01."},
    "R-TXN-04": {"name": "Unusual pattern (statistical model)", "group": "Unusual transactions",
                 "purpose": "Low-priority pointer to transactions an Isolation Forest finds atypical.",
                 "inputs": "Amount, timing and category features (needs at least 10 rows).",
                 "criterion": "Isolation Forest marks the transaction as an outlier and no explicit rule above applies. LOW.",
                 "limitations": "Model signal only, not a determination of anything; confidence is low by design."},
    "R-TXN-05": {"name": "Unusual for this party (FCAS)", "group": "Unusual transactions",
                 "purpose": "Optional review prioritisation with the Financial Contextual Anomaly Score: robust (median/MAD) deviation of the amount "
                            "for the account and for the same payee or payer, plus repeated payments to that party within 7 days.",
                 "inputs": "Amount, date and payee/payer (counterparty, else the normalised description); at least 10 rows per direction. Enabled per audit.",
                 "criterion": "FCAS = 0.40·amount + 0.30·party + 0.20·frequency + 0.10·time (time is 0 for date-only statements). Reported when FCAS ≥ 0.5 "
                              "and the transaction is in the top 5% of its direction, unless R-TXN-01..04 already reported it. LOW below 0.75, MEDIUM from 0.75.",
                 "limitations": "Unsupervised ranking with provisional thresholds; not a fraud probability. Evaluated only on a synthetic benchmark "
                                "(experiments/statement_anomaly)."},
    "R-DUP-01": {"name": "Possible duplicate payment", "group": "Duplicates",
                 "purpose": "Catch the same payee being paid the same amount twice in a short window.",
                 "inputs": "Payment dates, descriptions and amounts.",
                 "criterion": "Two or more payments with the same description and amount (default ≥ ₹1,000) within a window (default 7 days). MEDIUM.",
                 "limitations": "Recurring identical payments (rent instalments, salaries split by day) can match legitimately."},
    "R-DUP-02": {"name": "Exact duplicate rows", "group": "Duplicates",
                 "purpose": "Detect rows that are identical in every identifying field — often a double posting or a file exported twice.",
                 "inputs": "Date, amount, description and reference.",
                 "criterion": "Two or more transactions share date, amount, normalised description and reference. MEDIUM.",
                 "limitations": "Without a reference column, two genuine same-day payments of the same amount to the same payee also match."},
    "R-REF-02": {"name": "Reference used more than once", "group": "Duplicates",
                 "purpose": "A bank reference (UTR, cheque number) should identify one transaction.",
                 "inputs": "Reference column (only runs when references are present).",
                 "criterion": "The same reference (at least 4 characters, containing a digit) appears on transactions with a different date or amount. MEDIUM.",
                 "limitations": "Some exports reuse batch or invoice numbers as references; check what the column holds."},
    "R-BAL-01": {"name": "Running balance does not reconcile", "group": "Arithmetic",
                 "purpose": "Check that each row's balance equals the previous balance plus the amount.",
                 "inputs": "Running balance column and file order (only runs when balances are present).",
                 "criterion": "Previous balance + amount differs from the stated balance by more than ₹1. HIGH when most rows reconcile (isolated breaks); LOW and inconclusive when most rows do not.",
                 "limitations": "Statements that sort same-day rows differently from the bank, or omit rows, break the chain without an error in the books."},
    "R-PER-01": {"name": "Outside the audit period", "group": "Scope",
                 "purpose": "Keep the audit to the period being examined and show what was left out.",
                 "inputs": "Transaction dates and the audit period (only runs when a period is set).",
                 "criterion": "Transactions dated before the period start or after the period end are listed and excluded from all other checks. MEDIUM.",
                 "limitations": "Value-date vs posting-date differences can move items across a period boundary."},
    "R-REF-01": {"name": "Payments without a reference", "group": "Supporting evidence",
                 "purpose": "Large payments should carry a bank or document reference for traceability.",
                 "inputs": "Reference column (only runs when the file has one) and the document threshold.",
                 "criterion": "Payments at or above the document threshold (default ₹10,000) with an empty reference. LOW.",
                 "limitations": "Some banks leave the reference blank for internal transfers or charges."},
    "R-RND-01": {"name": "Large round-amount payments", "group": "Unusual transactions",
                 "purpose": "Optional check: round amounts are typical of advances, cash withdrawals and estimates, which need support.",
                 "inputs": "Payment amounts. Enabled per audit.",
                 "criterion": "Payments at or above a minimum (default ₹50,000) that are exact multiples of ₹10,000. LOW.",
                 "limitations": "Many legitimate payments (rent, fees, capital) are round; this is a prompt to check support, not a red flag."},
    "R-CF-01": {"name": "Negative net cash flow", "group": "Cash flow",
                "purpose": "Show whether the period consumed more cash than it generated.",
                "inputs": "All in-period amounts.", "criterion": "Total outflow exceeds total inflow for the period. HIGH.",
                "limitations": "A single account may not show the whole business."},
    "R-CF-02": {"name": "Thin cash margin", "group": "Cash flow",
                "purpose": "Warn when almost everything received was spent.", "inputs": "All in-period amounts.",
                "criterion": "Total outflow is more than 85% of total inflow. MEDIUM.", "limitations": "A single account may not show the whole business."},
    "R-CF-03": {"name": "High operating expenses", "group": "Cash flow",
                "purpose": "Show the weight of operating costs against receipts.", "inputs": "Amounts and assigned categories.",
                "criterion": "Operating expenses exceed 50% of total inflow. MEDIUM.", "limitations": "Depends on automatic category labels."},
    "R-DQ-01": {"name": "Rows not imported", "group": "Data quality",
                "purpose": "Make sure nothing silently disappeared from the audit.", "inputs": "Import validation report.",
                "criterion": "Rows in the source file that could not be read (bad date, bad amount, conflicting debit and credit) and were therefore not imported. LOW.",
                "limitations": "Those rows are outside every other check until the source file is corrected."},
    "R-INV-01": {"name": "Invoice payment not confirmed", "group": "Invoices",
                 "purpose": "Every invoice in the period should have a matching payment.", "inputs": "Uploaded invoices and the transactions.",
                 "criterion": "An invoice in the audit period has no confirmed matching payment. Mismatch HIGH, no candidate MEDIUM, unconfirmed candidate LOW.",
                 "limitations": "Bank and ledger systems are not connected, so a match is a candidate, never proof of settlement."},
    "R-INV-02": {"name": "Invoice fails validation", "group": "Invoices",
                 "purpose": "Catch arithmetic and required-field errors on invoices.", "inputs": "Extracted invoice values.",
                 "criterion": "Invoice arithmetic or required fields failed validation. Error HIGH, warning LOW.", "limitations": "OCR extraction errors can cause failures."},
    "R-INV-03": {"name": "Possible duplicate invoice", "group": "Invoices",
                 "purpose": "Avoid paying the same invoice twice.", "inputs": "Extracted invoice values.",
                 "criterion": "Two invoices share number, vendor and amount signals. HIGH.", "limitations": "Similarity signals only; not a fraud determination."},
    "R-DOC-01": {"name": "Payments without a supporting invoice", "group": "Supporting evidence",
                 "purpose": "Optional check that large payments are backed by an uploaded invoice.", "inputs": "Payments and invoice totals. Enabled per audit.",
                 "criterion": "Payments at or above the document threshold have no invoice with a matching total (±₹1). MEDIUM.",
                 "limitations": "An invoice may exist but not have been uploaded."},
    "R-POL-01": {"name": "Policy approval band applies", "group": "Policy",
                 "purpose": "Apply approval limits from your policy documents.", "inputs": "Policy rules you have approved on the Policies page, and payments.",
                 "criterion": "An approved policy rule sets a requirement for amounts in a band, and payments fall in that band. MEDIUM.",
                 "limitations": "Only approved rules are used. Whether each payment is the kind of spend the rule covers needs confirmation (optionally assisted by AI)."},
}


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def format_inr(value: float, decimals: int = 0) -> str:
    """Indian digit grouping: 1,86,45,628."""
    negative = value < 0
    value = abs(float(value))
    whole = int(value)
    frac = f"{value - whole:.{decimals}f}"[1:] if decimals else ""
    s = str(whole)
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        head = re.sub(r"(\d)(?=(\d{2})+$)", r"\1,", head)
        s = f"{head},{tail}"
    return f"{'-' if negative else ''}₹{s}{frac}"


def _date(value: Any) -> Optional[str]:
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return None
    try:
        ts = pd.Timestamp(value)
        return None if pd.isna(ts) else ts.strftime("%Y-%m-%d")
    except (ValueError, TypeError):
        return None


def _short(text: Any, limit: int = 60) -> str:
    text = " ".join(str(text or "").split()) or "Unlabelled transaction"
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _txn_ref(row: pd.Series) -> Dict[str, Any]:
    return {
        "row_id": int(row["row_id"]),
        "date": _date(row.get("transaction_date")),
        "description": str(row.get("description", "") or ""),
        "amount": round(float(row["amount"]), 2),
        "category": str(row.get("predicted_category", "") or ""),
    }


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def _evidence(kind: str, label: str, value: Any, source: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return {"kind": kind, "label": label, "value": value, "source": source}


@dataclass
class Finding:
    finding_id: str
    rule_id: str
    category: str
    title: str
    explanation: str
    severity: str
    status: str
    confidence: str
    confidence_reason: str
    reasoning: str
    recommended_action: str
    evidence: List[Dict[str, Any]]
    source_refs: List[Dict[str, Any]]
    amount: Optional[float] = None
    date: Optional[str] = None
    transactions: List[Dict[str, Any]] = field(default_factory=list)
    ai: Optional[Dict[str, Any]] = None
    rule_hits: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        rule = RULES[self.rule_id]
        return {
            "finding_id": self.finding_id,
            "rule_id": self.rule_id,
            "rule_name": rule["name"],
            "criterion": rule["criterion"],
            "rule_group": rule.get("group"),
            "rule_purpose": rule.get("purpose"),
            "rule_limitations": rule.get("limitations"),
            "origin": "rule",
            "category": self.category,
            "title": self.title,
            "explanation": self.explanation,
            "severity": self.severity,
            "severity_meaning": SEVERITY_MEANING[self.severity],
            "status": self.status,
            "confidence": self.confidence,
            "confidence_reason": self.confidence_reason,
            "reasoning": self.reasoning,
            "recommended_action": self.recommended_action,
            "evidence": self.evidence,
            "source_refs": self.source_refs,
            "amount": self.amount,
            "date": self.date,
            "transactions": self.transactions,
            "ai": self.ai,
            "rule_hits": self.rule_hits or [self.rule_id],
        }


@dataclass
class CheckResult:
    rule_ids: List[str]
    name: str
    status: str  # passed | flagged | skipped
    detail: str
    flagged: int = 0


# ---------------------------------------------------------------------------
# transaction rules
# ---------------------------------------------------------------------------

def transaction_findings(scored: pd.DataFrame, cfg: Optional[Dict[str, Any]] = None) -> Tuple[List[Finding], CheckResult]:
    """R-TXN-01..04: one finding per flagged transaction, listing every rule it hit."""
    CONFIG = merged(cfg)
    if scored.empty:
        return [], CheckResult(["R-TXN-01", "R-TXN-02", "R-TXN-03", "R-TXN-04"], "Unusual transactions", "skipped", "No transactions.")
    m = anomaly_detection.statistical_measures(scored)
    medians = {side: float(m.loc[m["direction"] == side, "median_abs"].iloc[0]) for side in ("in", "out") if (m["direction"] == side).any()}
    use_model = len(scored) >= anomaly_detection.MIN_ROWS_FOR_ISOLATION_FOREST
    findings: List[Finding] = []
    for idx, row in scored.iterrows():
        mult, sigma, z = m.at[idx, "multiple_of_median"], m.at[idx, "sigma"], m.at[idx, "category_z"]
        amount = float(row["amount"])
        abs_amount = abs(amount)
        hits: List[Tuple[str, str]] = []
        if pd.notna(mult) and mult >= CONFIG["txn_median_multiple"] and abs_amount > CONFIG["txn_min_amount"]:
            hits.append(("R-TXN-01", "HIGH" if mult >= CONFIG["txn_median_multiple_high"] else "MEDIUM"))
        if pd.notna(z) and abs(z) >= CONFIG["txn_category_z"]:
            hits.append(("R-TXN-02", "MEDIUM"))
        if pd.notna(sigma) and abs(sigma) >= CONFIG["txn_sigma"]:
            hits.append(("R-TXN-03", "MEDIUM"))
        if not hits and use_model and bool(row.get("is_anomaly")):
            hits.append(("R-TXN-04", "LOW"))
        if not hits:
            continue
        hits.sort(key=lambda h: SEVERITY_ORDER[h[1]])
        primary, severity = hits[0]
        ref = _txn_ref(row)
        side = "out" if amount < 0 else "in"
        median = medians.get(side, 0.0)
        kind = "payment" if side == "out" else "receipt"
        desc = _short(ref["description"])
        category = ref["category"] or "its category"
        if primary == "R-TXN-01":
            title = f"{desc}: {format_inr(abs_amount)} is {mult:.1f}× a typical {kind}"
        elif primary == "R-TXN-02":
            title = f"{desc}: unusually large for {category}"
        elif primary == "R-TXN-03":
            title = f"{desc}: {format_inr(abs_amount)} is far above the average {kind}"
        else:
            title = f"{desc}: {format_inr(abs_amount)} {kind} flagged by the statistical model"
        direction = "payment" if amount < 0 else "receipt"
        explanation = (
            f"This {direction} of {format_inr(abs_amount)} on {ref['date'] or 'an unknown date'} stands out from the rest of the account."
            if primary != "R-TXN-04" else
            f"The statistical model found this {direction} of {format_inr(abs_amount)} unusual compared with the account's normal activity "
            "(amount, timing and category together). No explicit threshold was crossed."
        )
        calc: List[Dict[str, Any]] = [_evidence("calculated", f"Median {kind} size", format_inr(median))]
        reasons: List[str] = []
        for rule_id, _ in hits:
            if rule_id == "R-TXN-01":
                calc.append(_evidence("calculated", "Multiple of median", f"{mult:.1f}×"))
                reasons.append(f"it is {mult:.1f}× the median {kind} of {format_inr(median)} (rule R-TXN-01 flags ≥{CONFIG['txn_median_multiple']:g}× above {format_inr(CONFIG['txn_min_amount'])}, HIGH at ≥{CONFIG['txn_median_multiple_high']:g}×)")
            elif rule_id == "R-TXN-02":
                calc.append(_evidence("calculated", f"Deviation within {category}", f"{z:.1f} standard deviations"))
                reasons.append(f"it is {abs(z):.1f} standard deviations from the {category} average (R-TXN-02 flags ≥{CONFIG['txn_category_z']:g})")
            elif rule_id == "R-TXN-03":
                calc.append(_evidence("calculated", f"Deviation from all {kind}s", f"{sigma:.1f} standard deviations"))
                reasons.append(f"it is {abs(sigma):.1f} standard deviations from the average {kind} (R-TXN-03 flags ≥{CONFIG['txn_sigma']:g})")
            else:
                calc.append(_evidence("calculated", "Model outlier score (0–1)", round(float(row.get("anomaly_score", 0.0)), 2)))
                reasons.append("the Isolation Forest model marked it as an outlier; no explicit threshold applies")
        evidence = [
            _evidence("observed", "Transaction", f"{ref['date'] or '—'} · {ref['description'] or '—'} · {format_inr(amount, 2)}",
                      {"type": "transaction", "row_id": ref["row_id"], "fields": ["transaction_date", "description", "amount"]}),
            _evidence("observed", "Category (assigned by classifier)", ref["category"] or "—",
                      {"type": "transaction", "row_id": ref["row_id"], "fields": ["predicted_category"]}),
            *calc,
        ]
        action = ("Check the invoice and approval for this payment and confirm it was authorised and recorded in the right account."
                  if amount < 0 else
                  "Confirm the source of this receipt (customer invoice, loan, capital or refund) and that it is recorded correctly.")
        findings.append(Finding(
            finding_id=f"TXN-{ref['row_id']}",
            rule_id=primary,
            category="transaction",
            title=title,
            explanation=explanation,
            severity=severity,
            status="needs_review",
            confidence="low" if primary == "R-TXN-04" else "high",
            confidence_reason=("Statistical model signal only." if primary == "R-TXN-04"
                               else "Exact calculation against a documented threshold."),
            reasoning="Flagged because " + "; ".join(reasons) + ".",
            recommended_action=action,
            evidence=evidence,
            source_refs=[{"type": "transaction", "row_id": ref["row_id"]}],
            amount=round(amount, 2),
            date=ref["date"],
            transactions=[ref],
            rule_hits=[h[0] for h in hits],
        ))
    check = CheckResult(["R-TXN-01", "R-TXN-02", "R-TXN-03", "R-TXN-04"], "Unusual transactions",
                        "flagged" if findings else "passed",
                        f"{len(scored)} transactions compared with the median receipt ({format_inr(medians.get('in', 0))}), median payment ({format_inr(medians.get('out', 0))}), category averages"
                        + (" and an Isolation Forest model." if use_model else ". (Too few rows for the statistical model.)"),
                        len(findings))
    return findings, check


def fcas_findings(scored: pd.DataFrame, already_reported: Iterable[int]) -> Tuple[List[Finding], CheckResult]:
    """R-TXN-05: FCAS review prioritisation (optional). Rows already reported by R-TXN-01..04 are not repeated."""
    from app.services import fcas_statement as fcas

    name = "Unusual for this party (FCAS)"
    if scored.empty:
        return [], CheckResult(["R-TXN-05"], name, "skipped", "No transactions.")
    result = fcas.score_statement(scored)
    if result["fcas_score"].isna().all():
        return [], CheckResult(["R-TXN-05"], name, "skipped", f"FCAS needs at least {fcas.MIN_ROWS} payments or receipts with dates.")
    reported = set(int(r) for r in already_reported)
    findings: List[Finding] = []
    overlap = 0
    for idx, s in result[result["fcas_flagged"] == True].iterrows():  # noqa: E712 - object column
        row = scored.loc[idx]
        if int(row["row_id"]) in reported:
            overlap += 1
            continue
        ref = _txn_ref(row)
        amount = abs(float(row["amount"]))
        score = float(s["fcas_score"])
        why = fcas.describe(s)
        party = s["fcas_peer_key"]
        evidence = [
            _evidence("observed", "Transaction", f"{ref['date'] or 'no date'} · {_short(ref['description'])} · {format_inr(amount)}", {"type": "transaction", "row_id": ref["row_id"]}),
            _evidence("calculated", "FCAS score (0–1)", f"{score:.2f}"),
            _evidence("calculated", "Amount vs the account (robust deviation)", f"{float(s['fcas_robust_amount']):.2f}"),
            _evidence("calculated", f"Amount vs '{party}' ({int(s['fcas_peer_n'])} rows, typical {format_inr(float(s['fcas_peer_median']))})",
                      f"{float(s['fcas_peer']):.2f}" + ("" if s["fcas_peer_available"] else " (too few rows for this party: account-level value used)")),
            _evidence("calculated", f"Other payments to this party in the previous {fcas.VELOCITY_DAYS} days", str(int(s["fcas_velocity_count"]))),
        ]
        findings.append(Finding(
            finding_id=f"FCAS-{ref['row_id']}", rule_id="R-TXN-05", category="transaction",
            title=f"{_short(ref['description'], 48)}: {format_inr(amount)} is unusual for this party",
            explanation=f"This {'payment' if float(row['amount']) < 0 else 'receipt'} was ranked for review because it is {why}.",
            severity="MEDIUM" if score >= 0.75 else "LOW", status="needs_review", confidence="low",
            confidence_reason="Unsupervised ranking score with provisional thresholds; it says what to look at first, not that anything is wrong.",
            reasoning=f"FCAS {score:.2f} (≥ {fcas.MIN_SCORE:g} and in the top {fcas.REVIEW_BUDGET:.0%} of its direction). Components: "
                      f"amount {float(s['fcas_robust_amount']):.2f}, party {float(s['fcas_peer']):.2f}, frequency {float(s['fcas_velocity']):.2f}.",
            recommended_action="Check the invoice or approval for this transaction and whether the amount or frequency is expected for this party.",
            evidence=evidence, source_refs=[{"type": "transaction", "row_id": ref["row_id"]}],
            amount=round(amount, 2), date=ref["date"], transactions=[ref], rule_hits=["R-TXN-05"],
        ))
    note = f" {overlap} more were already reported by R-TXN-01..04." if overlap else ""
    status = "flagged" if findings else "passed"
    detail = f"{len(findings)} transaction(s) ranked for review by FCAS.{note}" if findings else f"No transaction above the FCAS review threshold.{note}"
    return findings, CheckResult(["R-TXN-05"], name, status, detail, len(findings))


def duplicate_payment_findings(scored: pd.DataFrame, cfg: Optional[Dict[str, Any]] = None, exclude_groups: Optional[List[set]] = None) -> Tuple[List[Finding], CheckResult]:
    """R-DUP-01: same description + amount within a short window (clusters already reported as exact duplicates are skipped)."""
    CONFIG = merged(cfg)
    exclude_groups = exclude_groups or []
    name = "Duplicate payments"
    if scored.empty or "transaction_date" not in scored:
        return [], CheckResult(["R-DUP-01"], name, "skipped", "No dated transactions.")
    df = scored.copy()
    df["_date"] = pd.to_datetime(df["transaction_date"], errors="coerce")
    df["_desc"] = df.get("description", pd.Series("", index=df.index)).fillna("").astype(str).str.lower().str.replace(r"\s+", " ", regex=True).str.strip()
    df["_amt"] = df["amount"].astype(float).round(2)
    df = df[(df["_amt"] <= -CONFIG["dup_min_amount"]) & df["_date"].notna() & (df["_desc"] != "")]
    findings: List[Finding] = []
    window = CONFIG["dup_window_days"]
    for (desc, amt), group in df.groupby(["_desc", "_amt"]):
        if len(group) < 2:
            continue
        group = group.sort_values(["_date", "row_id"])
        cluster: List[pd.Series] = []
        clusters: List[List[pd.Series]] = []
        for _, row in group.iterrows():
            if cluster and (row["_date"] - cluster[-1]["_date"]).days > window:
                if len(cluster) > 1:
                    clusters.append(cluster)
                cluster = []
            cluster.append(row)
        if len(cluster) > 1:
            clusters.append(cluster)
        for rows in clusters:
            refs = [_txn_ref(r) for r in rows]
            ids = sorted(r["row_id"] for r in refs)
            if any(set(ids) <= group for group in exclude_groups):
                continue
            span = (rows[-1]["_date"] - rows[0]["_date"]).days
            findings.append(Finding(
                finding_id=f"DUP-{'-'.join(map(str, ids))}",
                rule_id="R-DUP-01",
                category="transaction",
                title=f"Possible duplicate payment: {_short(refs[0]['description'], 48)} {format_inr(abs(amt))} paid {len(rows)} times in {span + 1} days",
                explanation=f"The same payee description and the same amount appear {len(rows)} times within {span + 1} days.",
                severity="MEDIUM",
                status="needs_review",
                confidence="medium",
                confidence_reason="Exact match on description and amount; a person must confirm whether these are separate legitimate payments.",
                reasoning=f"R-DUP-01 groups payments of ≥{format_inr(CONFIG['dup_min_amount'])} with identical description and amount within {window} days. These {len(rows)} payments meet that test.",
                recommended_action="Compare the invoices behind each payment. If one is a repeat, request a refund or credit note from the payee.",
                evidence=[_evidence("observed", f"Payment {i + 1}", f"{r['date']} · {r['description']} · {format_inr(r['amount'], 2)}",
                                    {"type": "transaction", "row_id": r["row_id"], "fields": ["transaction_date", "description", "amount"]})
                          for i, r in enumerate(refs)],
                source_refs=[{"type": "transaction", "row_id": i} for i in ids],
                amount=round(float(amt) * len(rows), 2),
                date=refs[0]["date"],
                transactions=refs,
            ))
    check = CheckResult(["R-DUP-01"], name, "flagged" if findings else "passed",
                        f"Payments ≥ {format_inr(CONFIG['dup_min_amount'])} compared by description and amount within {window} days.",
                        len(findings))
    return findings, check


# ---------------------------------------------------------------------------
# cash-flow rules (dataset level)
# ---------------------------------------------------------------------------

def cash_flow_findings(analytics: Dict[str, Any], period: Tuple[Optional[str], Optional[str]], cfg: Optional[Dict[str, Any]] = None) -> Tuple[List[Finding], CheckResult]:
    CONFIG = merged(cfg)
    inflow = float(analytics.get("total_inflow") or 0.0)
    outflow = abs(float(analytics.get("total_outflow") or 0.0))
    net = float(analytics.get("net_cash_flow") or 0.0)
    opex = float(analytics.get("operating_expense_total") or 0.0)
    period_text = f"{period[0]} to {period[1]}" if period[0] else "the period"
    base_evidence = [
        _evidence("calculated", "Total inflow", format_inr(inflow), {"type": "dataset", "fields": ["amount"]}),
        _evidence("calculated", "Total outflow", format_inr(outflow), {"type": "dataset", "fields": ["amount"]}),
        _evidence("calculated", "Net cash flow", format_inr(net)),
    ]
    findings: List[Finding] = []
    if net < 0:
        findings.append(Finding(
            finding_id="CF-NEGATIVE", rule_id="R-CF-01", category="cash_flow",
            title=f"More money went out than came in ({format_inr(net)})",
            explanation=f"Between {period_text}, outflows of {format_inr(outflow)} exceeded inflows of {format_inr(inflow)}.",
            severity="HIGH", status="confirmed", confidence="high",
            confidence_reason="Calculated directly from every transaction in the file.",
            reasoning="R-CF-01 flags any period where total outflow exceeds total inflow.",
            recommended_action="Check whether the shortfall was funded (loan, capital, overdraft) and plan collections or cost reductions.",
            evidence=base_evidence, source_refs=[{"type": "dataset"}], amount=round(net, 2),
        ))
    elif inflow > 0 and outflow / inflow > CONFIG["cf_thin_margin_ratio"]:
        ratio = outflow / inflow
        findings.append(Finding(
            finding_id="CF-THIN", rule_id="R-CF-02", category="cash_flow",
            title=f"Outflow is {ratio:.0%} of inflow — little cash buffer",
            explanation=f"Only {format_inr(net)} of the {format_inr(inflow)} received in {period_text} was retained.",
            severity="MEDIUM", status="confirmed", confidence="high",
            confidence_reason="Calculated directly from every transaction in the file.",
            reasoning=f"R-CF-02 flags outflow above {CONFIG['cf_thin_margin_ratio']:.0%} of inflow; here it is {ratio:.1%}.",
            recommended_action="Review upcoming obligations against expected receipts for the next quarter.",
            evidence=base_evidence + [_evidence("calculated", "Outflow ÷ inflow", f"{ratio:.1%}")],
            source_refs=[{"type": "dataset"}], amount=round(net, 2),
        ))
    if inflow > 0 and opex / inflow > CONFIG["cf_opex_ratio"]:
        ratio = opex / inflow
        findings.append(Finding(
            finding_id="CF-OPEX", rule_id="R-CF-03", category="cash_flow",
            title=f"Operating expenses are {ratio:.0%} of inflow",
            explanation=f"Transactions classified as operating expenses total {format_inr(opex)} against inflow of {format_inr(inflow)}.",
            severity="MEDIUM", status="confirmed", confidence="medium",
            confidence_reason="Ratio is exact, but depends on the automatic category labels.",
            reasoning=f"R-CF-03 flags operating expenses above {CONFIG['cf_opex_ratio']:.0%} of inflow; here they are {ratio:.1%}.",
            recommended_action="Check the largest operating-expense items for misclassification or avoidable costs.",
            evidence=[_evidence("calculated", "Operating expenses", format_inr(opex), {"type": "dataset", "fields": ["predicted_category", "amount"]}),
                      _evidence("calculated", "Total inflow", format_inr(inflow)),
                      _evidence("calculated", "Operating expenses ÷ inflow", f"{ratio:.1%}")],
            source_refs=[{"type": "dataset"}], amount=round(-opex, 2),
        ))
    check = CheckResult(["R-CF-01", "R-CF-02", "R-CF-03"], "Cash flow", "flagged" if findings else "passed",
                        f"Inflow {format_inr(inflow)}, outflow {format_inr(outflow)}, net {format_inr(net)}.", len(findings))
    return findings, check


def data_quality_findings(quality: Dict[str, Any], row_count: int) -> Tuple[List[Finding], CheckResult]:
    """R-DQ-01: rows of the source file that are not part of the audit."""
    if not quality:
        return [], CheckResult(["R-DQ-01"], "Data completeness", "skipped", "No import report is stored for this dataset.")
    received = int(quality.get("total_rows_received") or row_count)
    if "rows_rejected" in quality:  # staged import
        rejected = int(quality.get("rows_rejected") or 0)
        parts = {"rows_with_unparseable_date": "with an unreadable date", "rows_with_missing_date": "without a date",
                 "rows_with_missing_amount": "with a missing or unreadable amount"}
    else:  # legacy upload: rows without a usable date or amount
        rejected = int(quality.get("rows_with_missing_date") or 0) + int(quality.get("rows_with_unparseable_date") or 0) + int(quality.get("rows_with_missing_amount") or 0)
        parts = {"rows_with_unparseable_date": "with an unreadable date", "rows_with_missing_date": "without a date",
                 "rows_with_missing_amount": "without an amount"}
    if rejected == 0:
        return [], CheckResult(["R-DQ-01"], "Data completeness", "passed", f"All {received} data rows were imported.")
    detail = [f"{int(quality.get(k) or 0)} {label}" for k, label in parts.items() if int(quality.get(k) or 0)]
    other = rejected - sum(int(quality.get(k) or 0) for k in parts)
    if other > 0:
        detail.append(f"{other} for other reasons (e.g. debit and credit both filled)")
    finding = Finding(
        finding_id="DQ-INCOMPLETE", rule_id="R-DQ-01", category="data_quality",
        title=f"{_plural(rejected, 'row')} of the source file {'is' if rejected == 1 else 'are'} not in this audit",
        explanation=f"Of {received} data rows, {rejected} could not be read: " + "; ".join(detail) + ". Every other check ran without them.",
        severity="LOW", status="confirmed", confidence="high",
        confidence_reason="Counted during import; each rejected row is listed with its line number in the import report.",
        reasoning="R-DQ-01 reports rows the importer could not read, because they are outside the audit.",
        recommended_action="Open the import report, correct those rows in the source export, and import the file again if they matter.",
        evidence=[_evidence("observed", "Rows received", received), _evidence("observed", "Rows not imported", rejected)]
                 + [_evidence("observed", "Breakdown", d) for d in detail],
        source_refs=[{"type": "dataset"}],
    )
    return [finding], CheckResult(["R-DQ-01"], "Data completeness", "flagged", finding.explanation, 1)


# ---------------------------------------------------------------------------
# invoice rules
# ---------------------------------------------------------------------------

def _in_period(invoice: InvoiceData, period: Tuple[Optional[str], Optional[str]]) -> Optional[bool]:
    if not invoice.invoice_date or not period[0]:
        return None
    slack = timedelta(days=CONFIG["invoice_period_slack_days"])
    start = date.fromisoformat(period[0]) - slack
    end = date.fromisoformat(period[1]) + slack
    return start <= invoice.invoice_date <= end


def invoice_findings(invoices: List[Dict[str, Any]], scored: pd.DataFrame, period: Tuple[Optional[str], Optional[str]]) -> Tuple[List[Finding], CheckResult, List[str]]:
    """R-INV-01..03 for this organisation's invoices dated within the audit period."""
    limitations: List[str] = []
    rule_ids = ["R-INV-01", "R-INV-02", "R-INV-03"]
    if not invoices:
        return [], CheckResult(rule_ids, "Invoices", "skipped", "No invoices have been uploaded for this organisation."), limitations
    parsed: List[Tuple[Dict[str, Any], InvoiceData]] = []
    undated = 0
    for record in invoices:
        try:
            invoice = InvoiceData(**record["extracted"])
        except Exception:
            continue
        inside = _in_period(invoice, period)
        if inside is None:
            undated += 1
            continue
        if inside:
            parsed.append((record, invoice))
    if undated:
        limitations.append(f"{undated} invoice(s) have no readable date and were not matched to this period.")
    if not parsed:
        return [], CheckResult(rule_ids, "Invoices", "skipped", "No uploaded invoices fall within this dataset's period."), limitations
    transactions = [{**r, "transaction_date": _date(r.get("transaction_date"))} for r in scored.to_dict(orient="records")]
    findings: List[Finding] = []
    for record, invoice in parsed:
        label = f"{invoice.vendor or 'Unknown vendor'} {invoice.invoice_number or invoice.invoice_id}"
        total = format_inr(invoice.total_amount or 0, 2)
        inv_ref = {"type": "invoice", "invoice_id": invoice.invoice_id}
        inv_ev = _evidence("observed", "Invoice", f"{label} · {invoice.invoice_date} · {total}", {**inv_ref, "fields": ["vendor", "invoice_number", "invoice_date", "total_amount"]})
        rec = reconcile_invoice(invoice, transactions)
        if rec.status != "MATCHED":
            severity, title = {
                "MISMATCH": ("HIGH", f"Invoice {label}: payment amount does not match"),
                "NO_MATCH": ("MEDIUM", f"Invoice {label}: no matching payment found"),
                "POSSIBLE_MATCH": ("LOW", f"Invoice {label}: likely payment found, not confirmed"),
            }.get(rec.status, ("MEDIUM", f"Invoice {label}: reconciliation needs review"))
            matched = rec.matched_transaction or {}
            evidence = [inv_ev, _evidence("calculated", "Best match score (0–1)", round(rec.match_score, 2))]
            refs = [inv_ref]
            if matched.get("row_id") is not None:
                evidence.append(_evidence("observed", "Candidate payment", f"{_date(matched.get('transaction_date')) or '—'} · {matched.get('description', '')} · {format_inr(float(matched.get('amount', 0)), 2)}",
                                          {"type": "transaction", "row_id": int(matched["row_id"])}))
                refs.append({"type": "transaction", "row_id": int(matched["row_id"])})
            evidence += [_evidence("calculated", s.name.replace("_", " ").capitalize(), f"{s.score:.2f} — {s.detail}") for s in rec.signals]
            findings.append(Finding(
                finding_id=f"INV-REC-{invoice.invoice_id}", rule_id="R-INV-01", category="invoice", title=title,
                explanation=f"Reconciliation status is {rec.status.replace('_', ' ').lower()}. " + (
                    "Reasons: " + ", ".join(r.replace("_", " ").lower() for r in rec.mismatch_reasons) + "." if rec.mismatch_reasons else ""),
                severity=severity, status="needs_review", confidence="medium",
                confidence_reason="Matching uses amount, date, vendor and reference signals; bank and ledger confirmation are not connected.",
                reasoning="R-INV-01 requires a confirmed payment for every invoice in the period. The system never treats a similar amount alone as proof of payment.",
                recommended_action="Find the payment for this invoice in the bank statement and record the reference, or mark it as outstanding.",
                evidence=evidence, source_refs=refs, amount=invoice.total_amount, date=str(invoice.invoice_date),
            ))
        validation = record.get("validation") or {}
        if validation.get("status") in ("ERROR", "WARNING"):
            issues = validation.get("issues") or []
            findings.append(Finding(
                finding_id=f"INV-VAL-{invoice.invoice_id}", rule_id="R-INV-02", category="invoice",
                title=f"Invoice {label}: {'fails' if validation['status'] == 'ERROR' else 'has warnings in'} validation",
                explanation="; ".join(i.get("message", "") for i in issues[:4]) or "Validation did not pass.",
                severity="HIGH" if validation["status"] == "ERROR" else "LOW", status="needs_review", confidence="high",
                confidence_reason="Deterministic arithmetic and required-field checks on the extracted values.",
                reasoning="R-INV-02 reports invoices whose totals or required fields fail validation; the extraction itself may also be at fault.",
                recommended_action="Compare the extracted values with the original invoice and obtain a corrected invoice if the supplier made an error.",
                evidence=[inv_ev] + [_evidence("calculated", (i.get("field") or "check").replace("_", " ").capitalize(), f"{i.get('severity')}: {i.get('message')}", inv_ref) for i in issues[:8]],
                source_refs=[inv_ref], amount=invoice.total_amount, date=str(invoice.invoice_date),
            ))
    seen: set = set()
    for record, invoice in parsed:
        others = [inv for _, inv in parsed if inv.invoice_id != invoice.invoice_id]
        dup = detect_duplicate(invoice, others)
        if dup.status == "POSSIBLE_DUPLICATE" and dup.matched_invoice_id:
            pair = tuple(sorted([invoice.invoice_id, dup.matched_invoice_id]))
            if pair in seen:
                continue
            seen.add(pair)
            findings.append(Finding(
                finding_id=f"INV-DUP-{pair[0]}-{pair[1]}", rule_id="R-INV-03", category="invoice",
                title=f"Possible duplicate invoice: {invoice.vendor or 'Unknown vendor'} {invoice.invoice_number or ''}".strip(),
                explanation=dup.explanation,
                severity="HIGH", status="needs_review", confidence="medium",
                confidence_reason="Similarity signals on number, vendor, amount and date; not a fraud determination.",
                reasoning=f"R-INV-03 flags invoice pairs with a duplicate score of {dup.duplicate_score:.2f}.",
                recommended_action="Check whether both invoices were paid. If so, request a credit note for one of them.",
                evidence=[_evidence("calculated", s.name.replace("_", " ").capitalize(), f"{s.score:.2f} — {s.detail}") for s in dup.signals],
                source_refs=[{"type": "invoice", "invoice_id": pair[0]}, {"type": "invoice", "invoice_id": pair[1]}],
                amount=invoice.total_amount, date=str(invoice.invoice_date),
            ))
    check = CheckResult(rule_ids, "Invoices", "flagged" if findings else "passed",
                        f"{len(parsed)} invoice(s) in the period checked for payment, validation and duplicates.", len(findings))
    return findings, check, limitations


def missing_document_findings(scored: pd.DataFrame, invoices: List[Dict[str, Any]], threshold: float) -> Tuple[List[Finding], CheckResult]:
    """R-DOC-01 (opt-in): large payments with no invoice of matching total."""
    totals = []
    for record in invoices:
        total = (record.get("extracted") or {}).get("total_amount")
        if total is not None:
            totals.append(abs(float(total)))
    debits = scored[scored["amount"].astype(float) <= -threshold]
    unsupported = [row for _, row in debits.iterrows() if not any(abs(abs(float(row["amount"])) - t) <= 1.0 for t in totals)]
    name = "Supporting documents"
    detail = f"{len(debits)} payment(s) above {format_inr(threshold)} compared with {len(totals)} invoice total(s)."
    if not unsupported:
        return [], CheckResult(["R-DOC-01"], name, "passed", detail)
    refs = sorted((_txn_ref(r) for r in unsupported), key=lambda r: r["amount"])
    total_value = sum(abs(r["amount"]) for r in refs)
    listed = refs[: CONFIG["max_listed_transactions"]]
    finding = Finding(
        finding_id="DOC-UNSUPPORTED", rule_id="R-DOC-01", category="supporting_documents",
        title=f"{_plural(len(refs), 'payment')} above {format_inr(threshold)} {'has' if len(refs) == 1 else 'have'} no matching invoice",
        explanation=f"These payments total {format_inr(total_value)}. No uploaded invoice has a matching amount.",
        severity="MEDIUM", status="needs_review", confidence="medium",
        confidence_reason="Matched on invoice total only; an invoice may exist but not have been uploaded.",
        reasoning=f"R-DOC-01 expects an invoice for each payment above {format_inr(threshold)}; {len(refs)} of {len(debits)} have none on file.",
        recommended_action="Upload or request the invoices for the listed payments, starting with the largest.",
        evidence=[_evidence("calculated", "Payments without an invoice", f"{len(refs)} of {len(debits)}, totalling {format_inr(total_value)}"),
                  _evidence("observed", "Invoice totals on file", len(totals))],
        source_refs=[{"type": "transaction", "row_id": r["row_id"]} for r in refs],
        amount=round(-total_value, 2), transactions=listed,
    )
    return [finding], CheckResult(["R-DOC-01"], name, "flagged", detail, 1)


# ---------------------------------------------------------------------------
# policy rules
# ---------------------------------------------------------------------------

_AMOUNT = r"(?:₹|rs\.?|inr)?\s*(\d[\d,]*(?:\.\d+)?)\s*(lakhs?|crores?|k)?\s*(?:₹|rs\.?|inr|rupees)?"
_ABOVE = re.compile(r"\b(?:above|over|exceeding|exceeds|more than|greater than|in excess of|beyond)\s+" + _AMOUNT, re.I)
_RANGE = re.compile(r"\bfrom\s+" + _AMOUNT + r"\s*(?:through|to|-|–|and)\s*" + _AMOUNT, re.I)
_REQUIREMENT = re.compile(r"\b(require|requires|required|must|should|need|needs)\b", re.I)
_SUBJECT = re.compile(r"\b(approv\w*|review\w*|receipt\w*|invoice\w*|quotation\w*|purchase order|authori[sz]\w*|sign[- ]?off)\b", re.I)
_MONEY_CONTEXT = re.compile(r"(₹|\brs\.?|\binr\b|rupees|lakh|crore)", re.I)


def _to_amount(number: str, unit: Optional[str]) -> Optional[float]:
    try:
        value = float(number.replace(",", ""))
    except ValueError:
        return None
    unit = (unit or "").lower()
    if unit.startswith("lakh"):
        value *= 100_000
    elif unit.startswith("crore"):
        value *= 10_000_000
    elif unit == "k":
        value *= 1_000
    return value


@dataclass
class PolicyBand:
    document_id: str
    document_name: str
    sentence: str
    lower: float
    upper: Optional[float]
    rule_id: Optional[str] = None
    version: int = 1
    approved_by: Optional[str] = None

    @property
    def proposal_id(self) -> str:
        digest = hashlib.sha256(f"{self.document_id}|{self.sentence}|{self.lower}|{self.upper}".encode()).hexdigest()[:10]
        return f"PR-{digest}"

    @property
    def key(self) -> str:
        if self.rule_id:
            return "POL-" + self.rule_id.split(".v")[0].removeprefix("PR-")
        digest = hashlib.sha256(f"{self.document_id}|{self.sentence}|{self.lower}|{self.upper}".encode()).hexdigest()[:10]
        return f"POL-{digest}"

    @property
    def label(self) -> str:
        return f"{format_inr(self.lower)}–{format_inr(self.upper)}" if self.upper else f"above {format_inr(self.lower)}"


def extract_policy_bands(documents: Iterable[Tuple[str, str, str]]) -> List[PolicyBand]:
    """Find sentences that attach a requirement to an amount threshold.

    `documents` yields (document_id, document_name, text). Only sentences that
    contain a requirement verb, an approval/evidence noun and a money amount
    are used, so the rule never invents a policy that is not written down.
    """
    bands: List[PolicyBand] = []
    seen = set()
    for document_id, name, text in documents:
        for sentence in re.split(r"(?<=[.;!?])\s+|\n+", text or ""):
            sentence = " ".join(sentence.split())
            if len(sentence) < 15 or not _REQUIREMENT.search(sentence) or not _SUBJECT.search(sentence) or not _MONEY_CONTEXT.search(sentence):
                continue
            candidates: List[Tuple[float, Optional[float]]] = []
            for m in _RANGE.finditer(sentence):
                lo, hi = _to_amount(m.group(1), m.group(2)), _to_amount(m.group(3), m.group(4))
                if lo and hi and hi > lo:
                    candidates.append((lo, hi))
            for m in _ABOVE.finditer(sentence):
                lo = _to_amount(m.group(1), m.group(2))
                if lo:
                    candidates.append((lo, None))
            for lo, hi in candidates:
                if lo < 100:  # percentages, day counts and similar are not amounts
                    continue
                key = (document_id, sentence, lo, hi)
                if key not in seen:
                    seen.add(key)
                    bands.append(PolicyBand(document_id, name, sentence, lo, hi))
    return bands


def policy_candidates(scored: pd.DataFrame, band: PolicyBand, cfg: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    CONFIG = merged(cfg)
    excluded = set(CONFIG["policy_excluded_categories"])
    df = scored[scored["amount"].astype(float) < 0]
    if "predicted_category" in df:
        df = df[~df["predicted_category"].astype(str).isin(excluded)]
    abs_amt = df["amount"].astype(float).abs()
    mask = abs_amt > band.lower if band.upper is None else (abs_amt >= band.lower) & (abs_amt <= band.upper)
    rows = df[mask].copy()
    rows["_abs"] = abs_amt[mask]
    return [_txn_ref(r) for _, r in rows.sort_values("_abs", ascending=False).iterrows()]


def policy_finding(band: PolicyBand, transactions: List[Dict[str, Any]]) -> Finding:
    total = sum(abs(t["amount"]) for t in transactions)
    listed = transactions[: CONFIG["max_listed_transactions"]]
    return Finding(
        finding_id=band.key, rule_id="R-POL-01", category="policy",
        title=f"{_plural(len(transactions), 'payment')} in the {band.label} approval band of {band.document_name}",
        explanation=f"Your policy says: “{band.sentence}” These payments, totalling {format_inr(total)}, are in that band.",
        severity="MEDIUM", status="needs_review", confidence="medium",
        confidence_reason="The amount band is matched exactly; whether each payment is the kind of spend the policy covers was not verified.",
        reasoning=(f"R-POL-01 applies policy rules you approved on the Policies page and lists payments in the rule's amount band "
                   f"(excluding {', '.join(CONFIG['policy_excluded_categories'])})."),
        recommended_action="Confirm the approval or evidence the policy requires exists for each listed payment.",
        evidence=[_evidence("retrieved", band.document_name, band.sentence, {"type": "document", "document_id": band.document_id}),
                  *([_evidence("observed", "Approved policy rule", f"{band.rule_id} (version {band.version}) — {band.label}" + (f", approved by {band.approved_by}" if band.approved_by else ""),
                               {"type": "policy_rule", "rule_id": band.rule_id})] if band.rule_id else []),
                  _evidence("calculated", "Payments in band", f"{len(transactions)} totalling {format_inr(total)}",
                            {"type": "transaction", "row_ids": [t["row_id"] for t in transactions][:200]})],
        source_refs=[{"type": "document", "document_id": band.document_id}] + [{"type": "transaction", "row_id": t["row_id"]} for t in transactions],
        amount=round(-total, 2), transactions=listed,
    )


# ---------------------------------------------------------------------------
# scope, duplicates, references and arithmetic (need the stored transaction fields)
# ---------------------------------------------------------------------------

def _norm(value: Any) -> str:
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return ""
    text = str(value)
    return "" if text.lower() in ("nan", "none") else " ".join(text.lower().split())


def period_findings(df: pd.DataFrame, start: Optional[str], end: Optional[str]) -> Tuple[pd.DataFrame, List[Finding], CheckResult]:
    """R-PER-01: split off transactions outside the audit period. Returns (in-period frame, findings, check)."""
    name = "Audit period"
    if not start and not end:
        return df, [], CheckResult(["R-PER-01"], name, "skipped", "No audit period is set, so every transaction is in scope.")
    dates = pd.to_datetime(df["transaction_date"], errors="coerce")
    mask = pd.Series(False, index=df.index)
    if start:
        mask |= dates < pd.Timestamp(start)
    if end:
        mask |= dates > pd.Timestamp(end)
    outside = df[mask]
    inside = df[~mask]
    label = f"{start or '…'} to {end or '…'}"
    if outside.empty:
        return inside, [], CheckResult(["R-PER-01"], name, "passed", f"All {len(df)} transactions fall within {label}.")
    refs = [_txn_ref(r) for _, r in outside.sort_values("transaction_date").iterrows()]
    total_in = sum(r["amount"] for r in refs if r["amount"] > 0)
    total_out = -sum(r["amount"] for r in refs if r["amount"] < 0)
    finding = Finding(
        finding_id="PER-OUTSIDE", rule_id="R-PER-01", category="scope",
        title=f"{_plural(len(refs), 'transaction')} dated outside {label} excluded",
        explanation=f"These transactions (inflow {format_inr(total_in)}, outflow {format_inr(total_out)}) are dated outside the audit period and were left out of every other check.",
        severity="MEDIUM", status="confirmed", confidence="high",
        confidence_reason="Exact date comparison against the period you set.",
        reasoning=f"R-PER-01 excludes transactions dated before {start or 'the start'} or after {end or 'the end'} of the audit period.",
        recommended_action="Check whether the file covers the right period, or whether these items belong to an adjacent period's audit.",
        evidence=[_evidence("calculated", "Transactions outside the period", f"{len(refs)} of {len(df)}"),
                  _evidence("observed", "Earliest / latest outside", f"{refs[0]['date']} / {refs[-1]['date']}")],
        source_refs=[{"type": "transaction", "row_id": r["row_id"]} for r in refs],
        amount=round(total_in - total_out, 2), transactions=refs[: CONFIG["max_listed_transactions"]],
    )
    return inside, [finding], CheckResult(["R-PER-01"], name, "flagged", f"{len(refs)} of {len(df)} transactions are outside {label}.", 1)


def exact_duplicate_findings(df: pd.DataFrame) -> Tuple[List[Finding], CheckResult, List[set]]:
    """R-DUP-02: identical date, amount, description and reference."""
    name = "Exact duplicate rows"
    if df.empty:
        return [], CheckResult(["R-DUP-02"], name, "skipped", "No transactions."), []
    keys = pd.DataFrame({
        "d": pd.to_datetime(df["transaction_date"], errors="coerce").dt.strftime("%Y-%m-%d"),
        "a": df["amount"].astype(float).round(2),
        "t": df.get("description", pd.Series("", index=df.index)).map(_norm),
        "r": df.get("reference_number", pd.Series("", index=df.index)).map(_norm),
    }, index=df.index)
    keys = keys[keys["d"].notna()]
    has_refs = bool((keys["r"] != "").any())
    findings: List[Finding] = []
    groups: List[set] = []
    for _, group in keys.groupby(["d", "a", "t", "r"]):
        if len(group) < 2:
            continue
        rows = df.loc[group.index].sort_values("row_id")
        refs = [_txn_ref(r) for _, r in rows.iterrows()]
        ids = [r["row_id"] for r in refs]
        groups.append(set(ids))
        amount = refs[0]["amount"]
        findings.append(Finding(
            finding_id=f"DUPX-{'-'.join(map(str, ids))}", rule_id="R-DUP-02", category="transaction",
            title=f"{_plural(len(ids), 'identical row')}: {_short(refs[0]['description'], 48)} {format_inr(abs(amount))} on {refs[0]['date']}",
            explanation=f"These rows match on date, amount, description{' and reference' if has_refs else ''}. A double posting or an overlapping export is the usual cause.",
            severity="MEDIUM", status="needs_review", confidence="high" if has_refs else "medium",
            confidence_reason="Every identifying field matches." if has_refs else "No reference column, so two genuine identical payments on the same day would also match.",
            reasoning="R-DUP-02 groups transactions whose date, amount, normalised description and reference are identical.",
            recommended_action="Check the bank statement: if the money moved once, remove the extra row from the books; if it moved twice, recover the duplicate payment.",
            evidence=[_evidence("observed", f"Row {i + 1}", f"T{r['row_id']} · {r['date']} · {r['description']} · {format_inr(r['amount'], 2)}",
                                {"type": "transaction", "row_id": r["row_id"]}) for i, r in enumerate(refs)],
            source_refs=[{"type": "transaction", "row_id": i} for i in ids], amount=round(amount * len(ids), 2), date=refs[0]["date"], transactions=refs,
        ))
    check = CheckResult(["R-DUP-02"], name, "flagged" if findings else "passed",
                        f"{len(df)} transactions compared on date, amount, description" + (" and reference." if has_refs else " (no references in this file)."), len(findings))
    return findings, check, groups


_REF_OK = re.compile(r"(?=.*\d).{4,}")


def reference_reuse_findings(df: pd.DataFrame, exclude_groups: List[set]) -> Tuple[List[Finding], CheckResult]:
    """R-REF-02: the same bank reference on transactions that differ in date or amount."""
    name = "Reused references"
    if "reference_number" not in df or not df["reference_number"].map(_norm).ne("").any():
        return [], CheckResult(["R-REF-02"], name, "skipped", "This file has no reference column, so references could not be compared.")
    refs_norm = df["reference_number"].map(_norm)
    findings: List[Finding] = []
    for ref, group in df[refs_norm.map(lambda r: bool(_REF_OK.fullmatch(r)))].groupby(refs_norm):
        if len(group) < 2:
            continue
        ids = set(int(i) for i in group["row_id"])
        if any(ids <= g for g in exclude_groups):
            continue
        rows = [_txn_ref(r) for _, r in group.sort_values("row_id").iterrows()]
        findings.append(Finding(
            finding_id=f"REF-{hashlib.sha256(ref.encode()).hexdigest()[:10]}", rule_id="R-REF-02", category="transaction",
            title=f"Reference {ref.upper()[:40]} appears on {len(rows)} different transactions",
            explanation="A bank reference normally identifies a single transaction. Here it is attached to transactions with different dates or amounts.",
            severity="MEDIUM", status="needs_review", confidence="medium",
            confidence_reason="Exact match on the reference text; what the column holds varies by bank and tool.",
            reasoning="R-REF-02 groups transactions sharing a reference of at least 4 characters that contains a digit.",
            recommended_action="Look the reference up in the bank statement and confirm which transaction it belongs to.",
            evidence=[_evidence("observed", f"T{r['row_id']}", f"{r['date']} · {r['description']} · {format_inr(r['amount'], 2)}", {"type": "transaction", "row_id": r["row_id"]}) for r in rows],
            source_refs=[{"type": "transaction", "row_id": r["row_id"]} for r in rows], amount=round(sum(r["amount"] for r in rows), 2), date=rows[0]["date"], transactions=rows,
        ))
    check = CheckResult(["R-REF-02"], name, "flagged" if findings else "passed", f"References compared across {len(df)} transactions.", len(findings))
    return findings, check


def balance_findings(df: pd.DataFrame) -> Tuple[List[Finding], CheckResult]:
    """R-BAL-01: previous balance + amount = balance, in the file's order."""
    from app.imports.validation import balance_order

    name = "Running balance"
    if "balance" not in df or pd.to_numeric(df["balance"], errors="coerce").notna().sum() < max(2, 0.5 * len(df)):
        return [], CheckResult(["R-BAL-01"], name, "skipped", "This file has no running-balance column (or too few balances), so the arithmetic check could not run.")
    rows = df.sort_values("row_id")
    records = [{"row_id": int(r["row_id"]), "amount": float(r["amount"]), "balance": float(r["balance"]) if pd.notna(r["balance"]) else None,
                "ref": r} for _, r in rows.iterrows()]
    order, fit, _ = balance_order(records)
    seq = records if order == "ascending" else list(reversed(records))
    breaks = []
    prev = None
    for r in seq:
        if r["balance"] is None:
            prev = None
            continue
        if prev is not None:
            expected = prev["balance"] + r["amount"]
            if abs(expected - r["balance"]) > 1.0:
                breaks.append((prev, r, expected))
        prev = r
    checked = sum(1 for r in seq if r["balance"] is not None) - 1
    if not breaks:
        return [], CheckResult(["R-BAL-01"], name, "passed", f"All {checked} consecutive balances reconcile ({order} file order).")
    inconclusive = fit < 0.5
    refs = [_txn_ref(b[1]["ref"]) for b in breaks]
    evidence = [_evidence("calculated", f"T{cur['row_id']}", f"previous balance {format_inr(p['balance'], 2)} + amount {format_inr(cur['amount'], 2)} = {format_inr(exp, 2)}, stated {format_inr(cur['balance'], 2)} (difference {format_inr(cur['balance'] - exp, 2)})",
                          {"type": "transaction", "row_id": cur["row_id"]}) for p, cur, exp in breaks[:20]]
    finding = Finding(
        finding_id="BAL-BREAKS", rule_id="R-BAL-01", category="arithmetic",
        title=f"Running balance does not reconcile on {_plural(len(breaks), 'row')}",
        explanation=(f"{len(breaks)} of {checked} rows: the stated balance is not the previous balance plus the amount." if not inconclusive else
                     f"Most rows ({len(breaks)} of {checked}) do not reconcile. The balance column may not be a per-transaction running balance, or rows are sorted differently from the bank."),
        severity="LOW" if inconclusive else "HIGH", status="inconclusive" if inconclusive else "confirmed", confidence="medium" if inconclusive else "high",
        confidence_reason="Exact arithmetic on the stated balances, in the file's order." if not inconclusive else "Arithmetic is exact, but the column's meaning is uncertain.",
        reasoning=f"R-BAL-01 recomputes each balance from the previous one ({order} order, ₹1 tolerance).",
        recommended_action="Compare these rows with the original bank statement: a break usually means a missing, edited or duplicated row.",
        evidence=evidence, source_refs=[{"type": "transaction", "row_id": r["row_id"]} for r in refs],
        transactions=refs[: CONFIG["max_listed_transactions"]],
    )
    return [finding], CheckResult(["R-BAL-01"], name, "flagged", finding.explanation, 1)


def missing_reference_findings(df: pd.DataFrame, threshold: float) -> Tuple[List[Finding], CheckResult]:
    """R-REF-01: large payments without a reference (only when the file carries references)."""
    name = "Payment references"
    if "reference_number" not in df or not df["reference_number"].map(_norm).ne("").any():
        return [], CheckResult(["R-REF-01"], name, "skipped", "This file has no reference column.")
    payments = df[df["amount"].astype(float) <= -threshold]
    missing = payments[payments["reference_number"].map(_norm) == ""]
    detail = f"{len(payments)} payment(s) at or above {format_inr(threshold)} checked for a reference."
    if missing.empty:
        return [], CheckResult(["R-REF-01"], name, "passed", detail)
    refs = sorted((_txn_ref(r) for _, r in missing.iterrows()), key=lambda r: r["amount"])
    total = -sum(r["amount"] for r in refs)
    finding = Finding(
        finding_id="REF-MISSING", rule_id="R-REF-01", category="supporting_documents",
        title=f"{_plural(len(refs), 'payment')} of {format_inr(threshold)} or more {'has' if len(refs) == 1 else 'have'} no reference",
        explanation=f"These payments total {format_inr(total)} and carry no bank or document reference, which makes them harder to trace.",
        severity="LOW", status="needs_review", confidence="high", confidence_reason="Exact check for an empty reference field.",
        reasoning=f"R-REF-01 expects a reference on payments at or above {format_inr(threshold)}.",
        recommended_action="Add the bank reference (UTR/cheque number) or the supporting document number to these entries.",
        evidence=[_evidence("calculated", "Payments without a reference", f"{len(refs)} of {len(payments)}, totalling {format_inr(total)}")],
        source_refs=[{"type": "transaction", "row_id": r["row_id"]} for r in refs], amount=round(-total, 2), transactions=refs[: CONFIG["max_listed_transactions"]],
    )
    return [finding], CheckResult(["R-REF-01"], name, "flagged", detail, 1)


def round_amount_findings(df: pd.DataFrame, minimum: float) -> Tuple[List[Finding], CheckResult]:
    """R-RND-01 (opt-in): large payments in exact multiples of ₹10,000."""
    name = "Round-amount payments"
    amounts = df["amount"].astype(float)
    hits = df[(amounts <= -minimum) & ((amounts.abs() % 10_000).round(2) == 0)]
    detail = f"Payments at or above {format_inr(minimum)} checked for exact multiples of ₹10,000."
    if hits.empty:
        return [], CheckResult(["R-RND-01"], name, "passed", detail)
    refs = sorted((_txn_ref(r) for _, r in hits.iterrows()), key=lambda r: r["amount"])
    total = -sum(r["amount"] for r in refs)
    finding = Finding(
        finding_id="RND-PAYMENTS", rule_id="R-RND-01", category="transaction",
        title=f"{_plural(len(refs), 'large round-amount payment')} totalling {format_inr(total)}",
        explanation="Round amounts are typical of advances, cash withdrawals, transfers and estimates. Each should have supporting paperwork.",
        severity="LOW", status="needs_review", confidence="medium", confidence_reason="Exact arithmetic; round amounts are often legitimate.",
        reasoning=f"R-RND-01 (enabled for this audit) lists payments of at least {format_inr(minimum)} that are exact multiples of ₹10,000.",
        recommended_action="Confirm the purpose and the supporting document for each listed payment.",
        evidence=[_evidence("calculated", "Round-amount payments", f"{len(refs)}, totalling {format_inr(total)}")],
        source_refs=[{"type": "transaction", "row_id": r["row_id"]} for r in refs], amount=round(-total, 2), transactions=refs[: CONFIG["max_listed_transactions"]],
    )
    return [finding], CheckResult(["R-RND-01"], name, "flagged", detail, 1)


def band_from_rule(rule: Dict[str, Any]) -> PolicyBand:
    return PolicyBand(rule["document_id"], rule["document_name"], rule["source_text"], float(rule["lower_amount"]),
                      float(rule["upper_amount"]) if rule["upper_amount"] is not None else None,
                      rule_id=rule["rule_id"], version=int(rule["version"]), approved_by=rule.get("reviewed_by"))
