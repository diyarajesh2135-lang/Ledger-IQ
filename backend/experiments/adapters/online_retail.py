"""Adapter for UCI Online Retail (dataset 352).

The adapter preserves negative quantities and prices. It does not infer fraud
labels and does not silently drop duplicates or incomplete identifiers.
"""
from pathlib import Path
from typing import Union
import pandas as pd
from ..quality import duplicate_statistics, missing_value_counts, require_columns
from ..schemas import AdapterResult, CANONICAL_TRANSACTION_COLUMNS

SOURCE_COLUMNS = ["InvoiceNo", "StockCode", "Description", "Quantity", "InvoiceDate", "UnitPrice", "CustomerID", "Country"]


def read_source(path: Union[str, Path]) -> pd.DataFrame:
    path = Path(path)
    if path.suffix.lower() in {".xlsx", ".xls"}: return pd.read_excel(path)
    raise ValueError(f"Unsupported UCI source file type: {path.suffix}")


def adapt(df: pd.DataFrame) -> AdapterResult:
    require_columns(df, SOURCE_COLUMNS, "UCI Online Retail")
    source = df.copy()
    parsed_dates = pd.to_datetime(source["InvoiceDate"], errors="coerce")
    invoice = source["InvoiceNo"].astype("string")
    quantity = pd.to_numeric(source["Quantity"], errors="coerce")
    unit_price = pd.to_numeric(source["UnitPrice"], errors="coerce")
    result = pd.DataFrame({
        "source_dataset": "uci_online_retail",
        "source_row_id": range(len(source)),
        "transaction_id": invoice,
        "product_id": source["StockCode"].astype("string"),
        "transaction_date": parsed_dates,
        "description": source["Description"].astype("string"),
        "quantity": quantity,
        "unit_price": unit_price,
        "transaction_amount": quantity * unit_price,
        "customer_id": source["CustomerID"].astype("string"),
        "country": source["Country"].astype("string"),
        "currency": "GBP",
        "is_cancellation": invoice.str.upper().str.startswith("C", na=False),
        "is_return": quantity < 0,
        "source_quantity": source["Quantity"],
        "source_unit_price": source["UnitPrice"],
    }, columns=CANONICAL_TRANSACTION_COLUMNS)
    quality = {
        "source_rows": len(source),
        "normalized_rows": len(result),
        "invalid_dates": int(parsed_dates.isna().sum()),
        "negative_quantity_rows": int((quantity < 0).sum()),
        "negative_unit_price_rows": int((unit_price < 0).sum()),
        "zero_unit_price_rows": int((unit_price == 0).sum()),
        "missing_value_statistics": missing_value_counts(source),
        "duplicate_statistics": duplicate_statistics(source),
        "cancelled_invoice_rows": int(result["is_cancellation"].sum()),
        "return_rows": int(result["is_return"].sum()),
        "unique_customers": int(source["CustomerID"].nunique(dropna=True)),
        "unique_countries": int(source["Country"].nunique(dropna=True)),
        "date_min": parsed_dates.min().isoformat() if not parsed_dates.dropna().empty else None,
        "date_max": parsed_dates.max().isoformat() if not parsed_dates.dropna().empty else None,
    }
    return AdapterResult(data=result, quality=quality, transformations=[
        "Mapped the eight UCI source columns to the canonical experimental transaction schema.",
        "Parsed InvoiceDate with errors coerced to missing and reported.",
        "Derived transaction_amount = Quantity * UnitPrice in source GBP; source values retained.",
        "Marked InvoiceNo values beginning with C as cancellations.",
        "Marked negative quantities as returns; negative transactions were retained.",
        "Retained missing identifiers/descriptions and duplicate rows for transparent analysis.",
    ])
