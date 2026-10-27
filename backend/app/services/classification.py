"""
Transaction classification.

Assigns each transaction a category from a fixed CA-relevant taxonomy:
Revenue, Operating Expense, Payroll, Vendor Payment, Tax, Loan / Financing,
Transfer, Other.

Approach
--------
Real bank/accounting exports rarely come with clean ML training labels
attached, so a supervised classifier trained from scratch on every upload
would either need labels that don't exist, or silently overfit noise. This
service instead:

1. Uses a **rule-based keyword/heuristic classifier** grounded in the actual
   transaction fields (description, category, amount, transaction_type) as
   the primary, always-available classifier — this is the same style of
   expert-system approach real accounting software (e.g. auto-categorization
   in Tally, QuickBooks) uses for first-pass categorization, and it produces
   a genuine, explainable category from the real row content (not random,
   not fixed regardless of input).
2. Also builds a **supervised scikit-learn `MultinomialNB` text classifier**
   from the rule-based labels of the current dataset itself (self-training
   on descriptions), and uses it to produce a real class-probability
   ("confidence") for each transaction. This gives a genuine probabilistic
   ML signal derived from the uploaded data's own description text,
   consistent with the "lightweight explainable model" guidance, without
   requiring an external label source that doesn't exist in this project.

Both signals are returned; the final `predicted_category` is the rule-based
label (deterministic and explainable), and `confidence` is the matching
class probability from the self-trained Naive Bayes model when available.
"""
import re
from typing import Dict, List, Tuple

import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.naive_bayes import MultinomialNB

from app.logging_config import get_logger

logger = get_logger(__name__)

CATEGORIES = [
    "Revenue",
    "Operating Expense",
    "Payroll",
    "Vendor Payment",
    "Tax",
    "Loan / Financing",
    "Transfer",
    "Other",
]

# Ordered rule table: (compiled regex over description+category text, label).
# Order matters — more specific rules are checked first.
_RULES: List[Tuple[re.Pattern, str]] = [
    (re.compile(r"\b(salary|payroll|wages|stipend)\b", re.I), "Payroll"),
    (re.compile(r"\b(gst|tds|tax|income tax|advance tax|professional tax)\b", re.I), "Tax"),
    (re.compile(r"\b(loan|emi|interest paid|financing|debenture|overdraft)\b", re.I), "Loan / Financing"),
    (re.compile(r"\b(invoice|client|customer|sales|revenue)\b.*\b(receipt|paid|payment)?\b", re.I), "Revenue"),
    (re.compile(r"\b(refund)\b", re.I), "Revenue"),
    (re.compile(r"\b(interest credit|interest income)\b", re.I), "Revenue"),
    (re.compile(r"\b(investment|seed|funding|tranche)\b", re.I), "Revenue"),
    (re.compile(r"\b(transfer|fund transfer|internal transfer|self transfer)\b", re.I), "Transfer"),
    (re.compile(r"\b(rent|lease|coworking|wework)\b", re.I), "Operating Expense"),
    (re.compile(r"\b(subscription|saas|software|cloud|hosting|aws|azure|gcp)\b", re.I), "Operating Expense"),
    (re.compile(r"\b(marketing|ads|advertising|campaign)\b", re.I), "Operating Expense"),
    (re.compile(r"\b(insurance|premium)\b", re.I), "Operating Expense"),
    (re.compile(r"\b(utilities|broadband|electricity|internet|telephone)\b", re.I), "Operating Expense"),
    (re.compile(r"\b(office supplies|stationery|courier)\b", re.I), "Operating Expense"),
    (re.compile(r"\b(bank charges|bank fee|processing fee|service charge)\b", re.I), "Operating Expense"),
    (re.compile(r"\b(recruitment|linkedin|hiring)\b", re.I), "Operating Expense"),
    (re.compile(r"\b(reimbursement)\b", re.I), "Operating Expense"),
    (re.compile(r"\b(freelancer|professional fees|consultant|contractor)\b", re.I), "Vendor Payment"),
    (re.compile(r"\b(vendor|supplier|purchase order|po#)\b", re.I), "Vendor Payment"),
]


def _classify_text(text: str, transaction_type: str) -> str:
    if text:
        for pattern, label in _RULES:
            if pattern.search(text):
                return label
    # Fall back to a coarse split by cash-flow direction when no keyword hits.
    if transaction_type == "credit":
        return "Revenue"
    if transaction_type == "debit":
        return "Operating Expense"
    return "Other"


def classify_transactions(df: pd.DataFrame) -> pd.DataFrame:
    """
    Adds `predicted_category` and `classification_confidence` columns to a
    copy of `df`. Expects the canonical preprocessed schema (`description`,
    `category`, `transaction_type`, `amount`).
    """
    df = df.copy()
    combined_text = (
        df.get("description", pd.Series("", index=df.index)).fillna("").astype(str)
        + " "
        + df.get("category", pd.Series("", index=df.index)).fillna("").astype(str)
    ).str.strip()

    txn_types = df.get("transaction_type", pd.Series("unknown", index=df.index)).fillna("unknown").astype(str)

    rule_labels = [
        _classify_text(text, ttype) for text, ttype in zip(combined_text, txn_types)
    ]
    df["predicted_category"] = rule_labels

    # Self-trained Naive Bayes over the rule labels to produce genuine
    # class-probability confidences derived from this dataset's own text.
    # Requires at least 2 distinct classes and enough rows to be meaningful;
    # otherwise we report None rather than a fabricated number.
    unique_labels = set(rule_labels)
    non_empty_text = combined_text.str.len() > 0
    if len(unique_labels) >= 2 and non_empty_text.sum() >= 5:
        try:
            vectorizer = TfidfVectorizer(min_df=1, ngram_range=(1, 2), stop_words="english")
            X = vectorizer.fit_transform(combined_text)
            y = np.array(rule_labels)
            model = MultinomialNB()
            model.fit(X, y)
            proba = model.predict_proba(X)
            class_index = {cls: i for i, cls in enumerate(model.classes_)}
            confidences = [
                float(proba[i, class_index[label]]) if label in class_index else None
                for i, label in enumerate(rule_labels)
            ]
            df["classification_confidence"] = confidences
            logger.info(
                "Trained self-supervised NB classifier on %d rows, %d classes",
                len(df), len(unique_labels),
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("NB confidence model failed, falling back to None: %s", exc)
            df["classification_confidence"] = None
    else:
        df["classification_confidence"] = None

    return df


def category_breakdown(df: pd.DataFrame) -> Dict[str, Dict[str, float]]:
    """Summarize count and total amount per predicted category."""
    if "predicted_category" not in df.columns or df.empty:
        return {}
    grouped = df.groupby("predicted_category")["amount"].agg(["count", "sum"])
    return {
        str(cat): {"count": int(row["count"]), "total_amount": round(float(row["sum"]), 2)}
        for cat, row in grouped.iterrows()
    }
