"""
Generates a small, realistic sample bank-statement-style CSV for local
testing of the ingestion/preprocessing pipeline. The data is synthetic and
seeded, so the output is identical on every run; it is committed as the test
fixture tests/fixtures/sample_transactions.csv (tests/test_fixtures.py checks
that the two stay identical).

Run:
    python scripts/generate_sample_data.py
"""
import random
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

random.seed(42)

OUTPUT_PATH = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "sample_transactions.csv"

VENDORS_DEBIT = [
    ("AWS Cloud Services", "Cloud Hosting"),
    ("Google Workspace", "Software Subscription"),
    ("Zomato Office Lunch", "Meals & Entertainment"),
    ("Uber for Business", "Travel"),
    ("WeWork Coworking", "Rent"),
    ("Payroll - Salary Batch", "Salaries"),
    ("Slack Technologies", "Software Subscription"),
    ("Airtel Business Broadband", "Utilities"),
    ("Freelancer - UI Design", "Professional Fees"),
    ("GST Payment", "Taxes"),
    ("TDS Payment", "Taxes"),
    ("Office Supplies - Amazon Business", "Office Supplies"),
    ("LinkedIn Talent Solutions", "Recruitment"),
    ("Facebook Ads", "Marketing"),
    ("Google Ads", "Marketing"),
    ("Employee Reimbursement - Travel", "Reimbursement"),
    ("Bank Charges", "Bank Fees"),
    ("Insurance Premium - Startup Cover", "Insurance"),
]

VENDORS_CREDIT = [
    ("Client Invoice - Acme Corp", "Sales Revenue"),
    ("Client Invoice - Beta Industries", "Sales Revenue"),
    ("Seed Investment Tranche", "Investment"),
    ("Interest Credit - Savings A/C", "Interest Income"),
    ("Client Invoice - Gamma Retail", "Sales Revenue"),
    ("Refund - Vendor Overpayment", "Refund"),
    ("Client Invoice - Delta Logistics", "Sales Revenue"),
]

ACCOUNTS = ["HDFC-CURR-4521", "ICICI-CURR-8890"]


def generate(n_rows: int = 250) -> pd.DataFrame:
    rows = []
    start_date = datetime(2025, 1, 1)
    balance = 1_250_000.0

    for i in range(n_rows):
        txn_date = start_date + timedelta(days=random.randint(0, 240))
        is_credit = random.random() < 0.28

        if is_credit:
            vendor, category = random.choice(VENDORS_CREDIT)
            amount = round(random.uniform(15000, 450000), 2)
        else:
            vendor, category = random.choice(VENDORS_DEBIT)
            amount = round(random.uniform(500, 95000), 2)

        # Deliberately inject a few realistic data-quality issues so the
        # preprocessing/validation stage has real things to catch/clean:
        withdrawal = "" if is_credit else amount
        deposit = amount if is_credit else ""
        balance += amount if is_credit else -amount

        rows.append(
            {
                "Txn Date": txn_date.strftime("%d-%m-%Y"),
                "Narration": vendor,
                "Withdrawal Amt.": withdrawal,
                "Deposit Amt.": deposit,
                "Closing Balance": round(balance, 2),
                "Category": category,
                "Account No": random.choice(ACCOUNTS),
                "Chq/Ref No": f"REF{100000 + i}",
            }
        )

    # Inject a handful of intentional messy rows to exercise validation:
    rows.append({  # missing date
        "Txn Date": "", "Narration": "Unrecognized Wire Transfer",
        "Withdrawal Amt.": 12000, "Deposit Amt.": "", "Closing Balance": balance - 12000,
        "Category": "", "Account No": ACCOUNTS[0], "Chq/Ref No": "REF999001",
    })
    rows.append({  # duplicate of an earlier row (same date/narration/amount pattern)
        **rows[5]
    })
    rows.append({  # currency-formatted amount string
        "Txn Date": "15-03-2025", "Narration": "Office Rent - Q1",
        "Withdrawal Amt.": "₹1,25,000.00", "Deposit Amt.": "", "Closing Balance": balance - 125000,
        "Category": "Rent", "Account No": ACCOUNTS[1], "Chq/Ref No": "REF999002",
    })

    df = pd.DataFrame(rows)
    return df


def main() -> None:
    df = generate()
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(OUTPUT_PATH, index=False, lineterminator="\n")  # same bytes on every OS
    print(f"Wrote {len(df)} rows to {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
