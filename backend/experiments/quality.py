"""Validation helpers for experimental datasets.

The helpers report problems rather than silently repairing source data. Any
repair belongs in an adapter and must be documented in its manifest.
"""
from typing import Iterable, Mapping, Optional
import pandas as pd


def require_columns(df: pd.DataFrame, required: Iterable[str], dataset_name: str = "dataset") -> None:
    missing = sorted(set(required) - set(df.columns))
    if missing:
        raise ValueError(f"{dataset_name} is missing required columns: {missing}")


def missing_value_counts(df: pd.DataFrame) -> dict[str, int]:
    return {str(k): int(v) for k, v in df.isna().sum().items() if int(v) > 0}


def duplicate_statistics(df: pd.DataFrame, subset: Optional[list[str]] = None) -> dict[str, int]:
    return {"duplicate_rows": int(df.duplicated(subset=subset).sum())}


def temporal_split(df: pd.DataFrame, date_column: str, test_fraction: float = 0.2) -> tuple[pd.DataFrame, pd.DataFrame]:
    if not 0 < test_fraction < 1:
        raise ValueError("test_fraction must be between 0 and 1")
    if date_column not in df:
        raise ValueError(f"Missing temporal split column: {date_column}")
    dates = pd.to_datetime(df[date_column], errors="coerce")
    if dates.isna().any():
        raise ValueError("Temporal split cannot run with invalid or missing dates")
    ordered = df.assign(__phase9a_date=dates).sort_values("__phase9a_date", kind="mergesort")
    cut = max(1, min(len(ordered) - 1, int(len(ordered) * (1 - test_fraction)))) if len(ordered) > 1 else len(ordered)
    return ordered.iloc[:cut].drop(columns="__phase9a_date"), ordered.iloc[cut:].drop(columns="__phase9a_date")


def assert_no_identifier_overlap(train: pd.DataFrame, test: pd.DataFrame, id_column: str) -> None:
    if id_column not in train or id_column not in test:
        raise ValueError(f"Both train and test require identifier column {id_column!r}")
    overlap = set(train[id_column].dropna()).intersection(set(test[id_column].dropna()))
    if overlap:
        raise ValueError(f"Train/test identifier overlap detected: {len(overlap)} records")


def target_leakage_columns(columns: Iterable[str], target: str, explicitly_allowed: Iterable[str] = ()) -> list[str]:
    allowed = set(explicitly_allowed)
    suspicious = {"isfraud", "fraud", "label", "target", "outcome", "chargeback"}
    return sorted(c for c in columns if c != target and c.lower() in suspicious and c not in allowed)


def validate_binary_target(series: pd.Series, target_name: str = "target") -> dict[str, int]:
    values = set(series.dropna().unique().tolist())
    if not values.issubset({0, 1, False, True}):
        raise ValueError(f"{target_name} must be binary 0/1; observed values: {sorted(map(str, values))[:10]}")
    return {str(k): int(v) for k, v in series.value_counts(dropna=False).to_dict().items()}
