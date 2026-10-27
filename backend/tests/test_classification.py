import pandas as pd

from app.services.classification import classify_transactions, category_breakdown, CATEGORIES


def _sample_df():
    return pd.DataFrame([
        {"row_id": 1, "description": "Payroll - Salary Batch", "category": "Salaries",
         "amount": -50000.0, "transaction_type": "debit"},
        {"row_id": 2, "description": "GST Payment", "category": "Taxes",
         "amount": -8000.0, "transaction_type": "debit"},
        {"row_id": 3, "description": "Client Invoice - Acme Corp", "category": "Sales Revenue",
         "amount": 120000.0, "transaction_type": "credit"},
        {"row_id": 4, "description": "AWS Cloud Services", "category": "Cloud Hosting",
         "amount": -4500.0, "transaction_type": "debit"},
        {"row_id": 5, "description": "Freelancer - UI Design", "category": "Professional Fees",
         "amount": -15000.0, "transaction_type": "debit"},
        {"row_id": 6, "description": "Bank Loan EMI", "category": "Financing",
         "amount": -22000.0, "transaction_type": "debit"},
        {"row_id": 7, "description": "Internal Transfer to Savings", "category": "",
         "amount": -30000.0, "transaction_type": "debit"},
    ])


def test_classify_assigns_meaningful_categories():
    df = classify_transactions(_sample_df())
    assert "predicted_category" in df.columns
    result = dict(zip(df["row_id"], df["predicted_category"]))
    assert result[1] == "Payroll"
    assert result[2] == "Tax"
    assert result[3] == "Revenue"
    assert result[4] == "Operating Expense"
    assert result[5] == "Vendor Payment"
    assert result[6] == "Loan / Financing"
    assert result[7] == "Transfer"
    # every predicted category must be from the fixed taxonomy
    assert set(df["predicted_category"]).issubset(set(CATEGORIES))


def test_classification_is_not_uniform_or_random():
    df = classify_transactions(_sample_df())
    # different inputs must not collapse to a single fixed category
    assert df["predicted_category"].nunique() > 1


def test_classify_produces_confidence_when_enough_data():
    df = classify_transactions(_sample_df())
    assert "classification_confidence" in df.columns
    # with >=5 rows and >=2 classes, we expect a real confidence score
    non_null = df["classification_confidence"].dropna()
    assert len(non_null) > 0
    assert non_null.between(0.0, 1.0).all()


def test_classify_handles_empty_description_gracefully():
    df = pd.DataFrame([
        {"row_id": 1, "description": "", "category": "", "amount": 500.0, "transaction_type": "credit"},
        {"row_id": 2, "description": "", "category": "", "amount": -500.0, "transaction_type": "debit"},
    ])
    classified = classify_transactions(df)
    # falls back to cash-flow-direction heuristic, not a crash
    assert classified.loc[classified["row_id"] == 1, "predicted_category"].iloc[0] == "Revenue"
    assert classified.loc[classified["row_id"] == 2, "predicted_category"].iloc[0] == "Operating Expense"


def test_category_breakdown_sums_match_dataset():
    df = classify_transactions(_sample_df())
    breakdown = category_breakdown(df)
    total_count = sum(v["count"] for v in breakdown.values())
    assert total_count == len(df)
    total_amount = sum(v["total_amount"] for v in breakdown.values())
    assert round(total_amount, 2) == round(float(df["amount"].sum()), 2)
