"""Real-data arithmetic validation of LedgerIQ analytics on UCI Online Retail II.

This is an isolated experiment, not a production route or model. It compares the
existing production analytics service with an independent Decimal-based
calculation on the unique 2009-12-01 through 2010-11-30 portion of Online Retail
II. The existing UCI Online Retail 352 workbook is read only to quantify
all-column overlap in the shared 2010-12-01 onward period.

No records are generated, relabeled, silently deduplicated, or written to the
project. Input workbooks must be obtained from the official UCI links in README.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN
import hashlib
import json
from pathlib import Path
import platform
from typing import Any

import pandas as pd

from app.services.analytics import compute_analytics
from experiments.adapters.online_retail import adapt as adapt_online_retail


UCI_502_URL = "https://archive.ics.uci.edu/dataset/502/online+retail+ii"
UCI_352_URL = "https://archive.ics.uci.edu/dataset/352/online+retail"
UCI_502_DOI = "https://doi.org/10.24432/C5CG6D"
UCI_352_DOI = "https://doi.org/10.24432/C5BW33"
CC_BY_4 = "https://creativecommons.org/licenses/by/4.0/"
CUTOVER = pd.Timestamp("2010-12-01")
SOURCE_COLUMNS = [
    "InvoiceNo", "StockCode", "Description", "Quantity", "InvoiceDate",
    "UnitPrice", "CustomerID", "Country",
]
RETAIL_II_ALIASES = {"Invoice": "InvoiceNo", "Price": "UnitPrice", "Customer ID": "CustomerID"}
MONEY_QUANTUM = Decimal("0.01")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(4 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def read_sheet(path: Path, sheet: str | int, is_retail_ii: bool) -> pd.DataFrame:
    frame = pd.read_excel(path, sheet_name=sheet, engine="openpyxl")
    if is_retail_ii:
        frame = frame.rename(columns=RETAIL_II_ALIASES)
    missing = sorted(set(SOURCE_COLUMNS) - set(frame.columns))
    if missing:
        raise ValueError(
            f"Unexpected workbook schema in {path.name}, sheet {sheet!r}: "
            f"missing {missing}; received columns {list(frame.columns)}"
        )
    frame = frame[SOURCE_COLUMNS].copy()
    frame["InvoiceDate"] = pd.to_datetime(frame["InvoiceDate"], errors="coerce")
    return frame


def sheet_names(path: Path) -> list[str]:
    with pd.ExcelFile(path, engine="openpyxl") as workbook:
        return list(workbook.sheet_names)


def _normalized_overlap_frame(frame: pd.DataFrame) -> pd.DataFrame:
    """Normalize Excel type differences without dropping/merging source rows."""
    result = frame[SOURCE_COLUMNS].copy()
    result["InvoiceNo"] = result["InvoiceNo"].astype("string").str.strip().str.upper()
    result["StockCode"] = result["StockCode"].astype("string").str.strip()
    result["Description"] = result["Description"].astype("string")
    result["Quantity"] = pd.to_numeric(result["Quantity"], errors="coerce").astype("Int64")
    result["InvoiceDate"] = pd.to_datetime(result["InvoiceDate"], errors="coerce")
    result["UnitPrice"] = pd.to_numeric(result["UnitPrice"], errors="coerce").astype("Float64")
    result["CustomerID"] = pd.to_numeric(result["CustomerID"], errors="coerce").astype("Int64")
    result["Country"] = result["Country"].astype("string")
    return result


def overlap_counts(online_retail_ii: pd.DataFrame, online_retail: pd.DataFrame) -> dict[str, Any]:
    """Compare all eight normalized fields as a duplicate-preserving multiset.

    Pandas row-content fingerprints are used to keep memory bounded; all eight
    source fields participate and duplicate multiplicity is preserved. These
    are high-confidence 64-bit fingerprints, not cryptographic proofs of
    identity; the report records this limitation explicitly.
    """
    left = _normalized_overlap_frame(online_retail_ii)
    right = _normalized_overlap_frame(online_retail)
    left_hashes = pd.util.hash_pandas_object(left, index=False, categorize=True).value_counts()
    right_hashes = pd.util.hash_pandas_object(right, index=False, categorize=True).value_counts()
    counts = pd.concat([left_hashes.rename("retail_ii"), right_hashes.rename("retail_352")], axis=1).fillna(0)
    matching_multiplicity = int(pd.concat(
        [counts["retail_ii"], counts["retail_352"]], axis=1
    ).min(axis=1).sum())
    excess_ii = int((counts["retail_ii"] - counts["retail_352"]).clip(lower=0).sum())
    excess_352 = int((counts["retail_352"] - counts["retail_ii"]).clip(lower=0).sum())
    return {
        "comparison_fields": SOURCE_COLUMNS,
        "online_retail_ii_shared_period_rows": int(len(left)),
        "online_retail_352_rows": int(len(right)),
        "all_column_row_fingerprint_matches_preserving_multiplicity": matching_multiplicity,
        "online_retail_ii_rows_without_matching_352_fingerprint": excess_ii,
        "online_retail_352_rows_without_matching_ii_fingerprint": excess_352,
        "fingerprint_method": "pandas 64-bit row-content fingerprint over all eight normalized columns; duplicate multiplicity preserved",
        "identity_caveat": "Content fingerprints are a practical high-confidence overlap check, not a cryptographic proof; no source row is dropped or deduplicated.",
    }


def _decimal(value: Any) -> Decimal | None:
    if value is None or pd.isna(value):
        return None
    try:
        result = Decimal(str(value))
        return result if result.is_finite() else None
    except (InvalidOperation, ValueError, TypeError):
        return None


def _rounded(value: Decimal) -> str:
    return str(value.quantize(MONEY_QUANTUM, rounding=ROUND_HALF_EVEN))


def independent_reference(frame: pd.DataFrame) -> dict[str, Any]:
    """Compute signed line value and monthly totals independently with Decimal."""
    totals = {"inflow": Decimal(0), "outflow": Decimal(0), "net": Decimal(0)}
    monthly: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"inflow": Decimal(0), "outflow": Decimal(0), "net": Decimal(0), "transaction_count": 0}
    )
    valid_amount_count = 0
    for quantity, price, timestamp in zip(frame["Quantity"], frame["UnitPrice"], frame["InvoiceDate"]):
        q = _decimal(quantity)
        p = _decimal(price)
        if q is None or p is None:
            continue
        amount = q * p
        valid_amount_count += 1
        totals["net"] += amount
        if amount > 0:
            totals["inflow"] += amount
        elif amount < 0:
            totals["outflow"] += amount
        if pd.notna(timestamp):
            month = str(pd.Timestamp(timestamp).to_period("M"))
            values = monthly[month]
            values["net"] += amount
            if amount > 0:
                values["inflow"] += amount
            elif amount < 0:
                values["outflow"] += amount
            values["transaction_count"] += 1
    signed_total = totals["net"]
    return {
        "total_transactions": int(len(frame)),
        "valid_amount_rows": valid_amount_count,
        "total_inflow": _rounded(totals["inflow"]),
        "total_outflow": _rounded(totals["outflow"]),
        "net_line_value": _rounded(signed_total),
        "average_line_value": _rounded(signed_total / valid_amount_count) if valid_amount_count else "0.00",
        "monthly_trend": [
            {
                "month": month,
                "inflow": _rounded(values["inflow"]),
                "outflow": _rounded(values["outflow"]),
                "net": _rounded(values["net"]),
                "transaction_count": int(values["transaction_count"]),
            }
            for month, values in sorted(monthly.items())
        ],
        "rounding": "Amounts are Quantity × UnitPrice in GBP; final displayed totals are quantized to 0.01 using ROUND_HALF_EVEN to mirror Python round(..., 2).",
    }


def compare_outputs(application: dict[str, Any], reference: dict[str, Any]) -> dict[str, Any]:
    monetary_fields = {
        "total_inflow": "total_inflow",
        "total_outflow": "total_outflow",
        "net_cash_flow": "net_line_value",
        "average_transaction_value": "average_line_value",
    }
    aggregate = {}
    for app_field, reference_field in monetary_fields.items():
        app_value = Decimal(str(application[app_field]))
        reference_value = Decimal(str(reference[reference_field]))
        aggregate[app_field] = {
            "application": str(app_value),
            "independent_reference": str(reference_value),
            "absolute_error_gbp": str(abs(app_value - reference_value).quantize(MONEY_QUANTUM)),
            "match_to_penny": abs(app_value - reference_value) <= MONEY_QUANTUM,
        }
    app_months = {row["month"]: row for row in application["monthly_trend"]}
    ref_months = {row["month"]: row for row in reference["monthly_trend"]}
    month_mismatches = []
    max_monthly_error = Decimal(0)
    for month in sorted(set(app_months) | set(ref_months)):
        a = app_months.get(month)
        r = ref_months.get(month)
        if a is None or r is None:
            month_mismatches.append({"month": month, "reason": "month missing from one side"})
            continue
        differences = {}
        for field in ("inflow", "outflow", "net"):
            difference = abs(Decimal(str(a[field])) - Decimal(str(r[field])))
            max_monthly_error = max(max_monthly_error, difference)
            if difference > MONEY_QUANTUM:
                differences[field] = str(difference)
        if int(a["transaction_count"]) != int(r["transaction_count"]):
            differences["transaction_count"] = {
                "application": int(a["transaction_count"]),
                "independent_reference": int(r["transaction_count"]),
            }
        if differences:
            month_mismatches.append({"month": month, "differences": differences})
    aggregate_match = all(item["match_to_penny"] for item in aggregate.values())
    count_match = int(application["total_transactions"]) == int(reference["total_transactions"])
    passed = aggregate_match and count_match and not month_mismatches
    return {
        "passed": passed,
        "aggregate_comparisons": aggregate,
        "application_line_count_matches_source_rows": count_match,
        "application_month_count": len(app_months),
        "reference_month_count": len(ref_months),
        "monthly_mismatch_count": len(month_mismatches),
        "maximum_monthly_absolute_error_gbp": str(max_monthly_error.quantize(MONEY_QUANTUM)),
        "monthly_mismatch_examples": month_mismatches[:20],
        "interpretation": "This is a deterministic arithmetic check on real invoice-line merchandise values; it is not a fraud, classification, cash-flow, risk-score, or accounting-compliance accuracy evaluation.",
    }


def source_profile(frame: pd.DataFrame) -> dict[str, Any]:
    invoice = frame["InvoiceNo"].astype("string").str.strip().str.upper()
    quantity = pd.to_numeric(frame["Quantity"], errors="coerce")
    price = pd.to_numeric(frame["UnitPrice"], errors="coerce")
    amount = quantity * price
    dates = pd.to_datetime(frame["InvoiceDate"], errors="coerce")
    return {
        "rows": int(len(frame)),
        "date_min": dates.min().isoformat() if dates.notna().any() else None,
        "date_max": dates.max().isoformat() if dates.notna().any() else None,
        "invalid_dates": int(dates.isna().sum()),
        "missing_by_column": {str(column): int(count) for column, count in frame.isna().sum().items()},
        "exact_duplicate_source_rows_retained": int(frame.duplicated().sum()),
        "cancellation_invoice_rows": int(invoice.str.startswith("C", na=False).sum()),
        "negative_quantity_rows": int((quantity < 0).sum()),
        "negative_line_value_rows": int((amount < 0).sum()),
        "zero_unit_price_rows": int((price == 0).sum()),
        "unique_invoices": int(invoice.nunique(dropna=True)),
        "unique_customers": int(frame["CustomerID"].nunique(dropna=True)),
        "unique_products": int(frame["StockCode"].nunique(dropna=True)),
        "unique_countries": int(frame["Country"].nunique(dropna=True)),
        "signed_line_value_gbp_unrounded": str(_decimal(amount.sum())),
    }


def write_markdown(path: Path, report: dict[str, Any]) -> None:
    experiment = report["experiment"]
    comparison = report["numeric_comparison"]
    overlap = report["overlap"]
    lines = [
        "# UCI Online Retail II — LedgerIQ Analytics Arithmetic Validation",
        "",
        f"**Status:** {'PASS' if comparison['passed'] else 'FAIL'} — executed on real UCI source records; no production code changed.",
        "",
        "## Scope",
        "",
        "- Evaluated the existing `backend/app/services/analytics.py` calculation functions on the distinct 2009-12-01 through 2010-11-30 Online Retail II period.",
        "- Compared application totals/monthly results to an independent Decimal calculation from original quantity × unit price.",
        "- The other UCI workbook was used only to measure all-column row-fingerprint overlap for the shared period.",
        "- This is merchandise invoice-line arithmetic, not cash-flow validation, fraud evaluation, expense classification, credit risk, or GST/compliance validation.",
        "",
        "## Experiment results",
        "",
        f"- Unique-period rows evaluated: **{experiment['rows_evaluated']:,}**",
        f"- Period: **{experiment['period_start']} to {experiment['period_end']}**",
        f"- Duplicate source rows retained: **{experiment['exact_duplicate_rows_retained']:,}**",
        f"- Monthly mismatch count (all amounts and row counts): **{comparison['monthly_mismatch_count']}**",
        f"- Maximum monthly absolute error: **£{comparison['maximum_monthly_absolute_error_gbp']}**",
        "",
        "### Aggregate comparison",
        "",
        "| Measure | Application | Independent Decimal reference | Absolute difference |",
        "|---|---:|---:|---:|",
    ]
    for name, item in comparison["aggregate_comparisons"].items():
        lines.append(f"| `{name}` | {item['application']} | {item['independent_reference']} | £{item['absolute_error_gbp']} |")
    lines.extend([
        "",
        "## Online Retail II overlap check",
        "",
        f"- Shared-window rows in Online Retail II: **{overlap['online_retail_ii_shared_period_rows']:,}**",
        f"- Rows in Online Retail 352: **{overlap['online_retail_352_rows']:,}**",
        f"- Matching all-column row fingerprints, duplicate multiplicity preserved: **{overlap['all_column_row_fingerprint_matches_preserving_multiplicity']:,}**",
        f"- Online Retail II excess unmatched fingerprints: **{overlap['online_retail_ii_rows_without_matching_352_fingerprint']:,}**",
        f"- Online Retail 352 excess unmatched fingerprints: **{overlap['online_retail_352_rows_without_matching_ii_fingerprint']:,}**",
        "",
        overlap["identity_caveat"],
        "",
        "## Interpretation and limits",
        "",
        "Passing shows only that the app's generic in/out/net/month aggregation matched independently computed merchandise-line totals to the penny on this one real source period. It does not establish that retail invoice lines are bank transactions, that anomaly or risk flags are correct, or that any fraud/compliance claim is valid. Retailer is UK-based and source values are sterling. Cancellations/returns are retained, not classified as fraud.",
        "",
        "Raw workbooks are not included. See `results.json` for source URLs, workbook/archive SHA-256 values, sheet/source-quality profiles, overlap detail, and exact output values.",
        "",
        "## Sources",
        "",
        f"- UCI Online Retail II: {UCI_502_URL} (Chen, 2012; DOI {UCI_502_DOI}; CC BY 4.0).",
        f"- UCI Online Retail: {UCI_352_URL} (Chen, 2015; DOI {UCI_352_DOI}; CC BY 4.0).",
        f"- CC BY 4.0: {CC_BY_4}.",
        "",
    ])
    path.write_text("\n".join(lines), encoding="utf-8")


def run(args: argparse.Namespace) -> dict[str, Any]:
    retail_ii_path = args.online_retail_ii.resolve()
    retail_path = args.online_retail.resolve()
    if not retail_ii_path.is_file() or not retail_path.is_file():
        raise FileNotFoundError("Both official UCI workbooks must exist locally; see the README for URLs.")

    ii_sheets = sheet_names(retail_ii_path)
    retail_ii = {name: read_sheet(retail_ii_path, name, True) for name in ii_sheets}
    if not ii_sheets:
        raise ValueError("Online Retail II workbook has no worksheets")
    retail_352_sheet = sheet_names(retail_path)[0]
    retail_352 = read_sheet(retail_path, retail_352_sheet, False)

    ii_all = pd.concat(list(retail_ii.values()), ignore_index=True)
    dates = pd.to_datetime(ii_all["InvoiceDate"], errors="coerce")
    ii_shared = ii_all.loc[dates.ge(CUTOVER)].copy()
    overlap = overlap_counts(ii_shared, retail_352)

    # Online Retail II sheet 1 contains several days after the ID 352 start;
    # filter by event date, not worksheet name, to create a truly non-overlapping
    # early period for this experiment.
    early_sheet = retail_ii[ii_sheets[0]]
    early_dates = pd.to_datetime(early_sheet["InvoiceDate"], errors="coerce")
    evaluation_raw = early_sheet.loc[early_dates.lt(CUTOVER)].copy()
    if evaluation_raw.empty:
        raise ValueError("No Online Retail II records exist before the shared-period cutoff")
    if evaluation_raw["InvoiceDate"].isna().any() or evaluation_raw["InvoiceDate"].max() >= CUTOVER:
        raise ValueError("The selected experiment window is not strictly before 2010-12-01")

    # Confirm that the project’s existing UCI adapter can ingest the actual
    # workbook’s alternate header spellings after an explicit source rename.
    adapted = adapt_online_retail(evaluation_raw)
    canonical = adapted.data
    app_input = pd.DataFrame({
        "row_id": canonical["source_row_id"].astype("int64"),
        "transaction_date": pd.to_datetime(canonical["transaction_date"], errors="coerce"),
        "description": canonical["description"].astype("string").fillna(""),
        "amount": pd.to_numeric(canonical["transaction_amount"], errors="coerce").astype("float64"),
    })
    app_result = compute_analytics(app_input)
    reference = independent_reference(evaluation_raw)
    comparison = compare_outputs(app_result, reference)
    profile = source_profile(evaluation_raw)

    report: dict[str, Any] = {
        "experiment_id": "ledgeriq-uci-online-retail-ii-analytics-arithmetic-v1",
        "status": "executed",
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "experiment": {
            "feature": "existing production financial analytics aggregation",
            "rows_evaluated": int(len(evaluation_raw)),
            "period_start": str(evaluation_raw["InvoiceDate"].min().date()),
            "period_end": str(evaluation_raw["InvoiceDate"].max().date()),
            "cutoff_exclusive": str(CUTOVER.date()),
            "exact_duplicate_rows_retained": profile["exact_duplicate_source_rows_retained"],
            "unit_of_observation": "UCI invoice-line item; each source row retained, including duplicate-looking lines, cancellation invoices, and returns",
            "amount_definition": "Quantity × UnitPrice, in GBP; this is merchandise line value, not bank cash movement",
            "baseline": "Independent Decimal accumulation from raw Quantity × Price with final totals rounded to 0.01 using ROUND_HALF_EVEN",
            "leakage_controls": "No model is fitted. The evaluation period is filtered strictly before 2010-12-01 and therefore does not overlap the existing Online Retail 352 time window. The shared later window is used only for source-overlap measurement, not for this arithmetic experiment.",
            "metrics": ["aggregate inflow/outflow/net to the penny", "mean line value to the penny", "monthly in/out/net to the penny", "monthly line counts", "source row count"],
            "conclusions_allowed": "Numerical correctness of generic application aggregations on this source schema and period only.",
            "conclusions_forbidden": ["fraud accuracy", "confirmed anomaly quality", "cash-flow correctness for businesses", "expense classification accuracy", "calibrated risk", "audit/compliance effectiveness", "Indian GST or OCR accuracy"],
        },
        "sources": {
            "uci_online_retail_ii": {
                "dataset_id": 502, "url": UCI_502_URL, "doi": UCI_502_DOI,
                "license": "CC BY 4.0", "workbook_name": retail_ii_path.name,
                "workbook_sha256": sha256_file(retail_ii_path), "sheets": ii_sheets,
                "official_archive_sha256": sha256_file(args.online_retail_ii_archive) if args.online_retail_ii_archive and args.online_retail_ii_archive.is_file() else None,
            },
            "uci_online_retail_352_overlap_comparator": {
                "dataset_id": 352, "url": UCI_352_URL, "doi": UCI_352_DOI,
                "license": "CC BY 4.0", "workbook_name": retail_path.name,
                "workbook_sha256": sha256_file(retail_path),
                "official_archive_sha256": sha256_file(args.online_retail_archive) if args.online_retail_archive and args.online_retail_archive.is_file() else None,
            },
            "retrieved_from_official_uci_archives_on": args.retrieved_on,
            "attribution": "Chen, D. (2012). Online Retail II [Dataset]. UCI Machine Learning Repository. https://doi.org/10.24432/C5CG6D. CC BY 4.0.",
            "raw_workbooks_in_project": False,
        },
        "source_profile_evaluation_period": profile,
        "source_profile_online_retail_ii_sheets": {name: source_profile(frame) for name, frame in retail_ii.items()},
        "source_profile_online_retail_352": source_profile(retail_352),
        "overlap": overlap,
        "application_output": {
            "total_transactions": app_result["total_transactions"],
            "total_inflow": app_result["total_inflow"],
            "total_outflow": app_result["total_outflow"],
            "net_cash_flow": app_result["net_cash_flow"],
            "average_transaction_value": app_result["average_transaction_value"],
            "monthly_trend": app_result["monthly_trend"],
        },
        "independent_reference": reference,
        "numeric_comparison": comparison,
        "environment": {"python": platform.python_version(), "pandas": pd.__version__},
        "raw_data_handling": "Official workbooks were staged under /tmp for this run and are not copied to the repository or deliverable ZIP.",
    }
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "results.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    write_markdown(args.output_dir / "RESULTS.md", report)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--online-retail-ii", type=Path, required=True, help="Official UCI 502 XLSX workbook")
    parser.add_argument("--online-retail", type=Path, required=True, help="Official UCI 352 XLSX workbook, used only to measure overlap")
    parser.add_argument("--online-retail-ii-archive", type=Path, help="Optional official 502 ZIP, recorded by hash only")
    parser.add_argument("--online-retail-archive", type=Path, help="Optional official 352 ZIP, recorded by hash only")
    parser.add_argument("--retrieved-on", default=datetime.now(timezone.utc).date().isoformat())
    parser.add_argument("--output-dir", type=Path, required=True, help="Project experiment results directory")
    args = parser.parse_args()
    report = run(args)
    print(json.dumps({
        "status": report["status"],
        "rows_evaluated": report["experiment"]["rows_evaluated"],
        "period": [report["experiment"]["period_start"], report["experiment"]["period_end"]],
        "numeric_passed": report["numeric_comparison"]["passed"],
        "monthly_mismatch_count": report["numeric_comparison"]["monthly_mismatch_count"],
        "overlap": report["overlap"],
        "results_dir": str(args.output_dir.resolve()),
    }, indent=2, ensure_ascii=False))
    if not report["numeric_comparison"]["passed"]:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
