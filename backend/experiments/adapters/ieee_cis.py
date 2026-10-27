"""Schema adapter for the access-controlled IEEE-CIS Fraud Detection data."""
from pathlib import Path
from typing import Optional
import pandas as pd
from ..quality import assert_no_identifier_overlap, missing_value_counts, require_columns, target_leakage_columns, validate_binary_target
from ..schemas import AdapterResult

TRANSACTION_REQUIRED = ["TransactionID"]
TRAIN_REQUIRED = ["TransactionID", "isFraud"]


def read_csv(path: str | Path) -> pd.DataFrame:
    return pd.read_csv(path)


def prepare_train(train_transaction: pd.DataFrame, train_identity: Optional[pd.DataFrame] = None) -> AdapterResult:
    require_columns(train_transaction, TRAIN_REQUIRED, "IEEE-CIS train_transaction")
    validate_binary_target(train_transaction["isFraud"], "isFraud")
    result = train_transaction.copy()
    if train_identity is not None:
        require_columns(train_identity, TRANSACTION_REQUIRED, "IEEE-CIS train_identity")
        if train_identity["TransactionID"].duplicated().any(): raise ValueError("Identity TransactionID must be unique before joining")
        result = result.merge(train_identity, on="TransactionID", how="left", suffixes=("", "_identity"), validate="one_to_one")
    leakage = target_leakage_columns(result.columns, "isFraud")
    return AdapterResult(data=result, quality={"rows": len(result), "columns": len(result.columns), "missing_value_statistics": missing_value_counts(result), "label_distribution": validate_binary_target(result["isFraud"], "isFraud"), "target_leakage_columns": leakage}, transformations=[
        "Preserved TransactionID and isFraud without relabeling.",
        "Left-joined identity features on TransactionID when supplied; unmatched identity rows remain missing.",
        "Did not impute or fit encoders, preserving train-only fitting for later experiments.",
    ], warnings=["Dataset access is controlled by Kaggle competition rules; no real IEEE-CIS files are bundled by this project."])


def prepare_train_test(train: pd.DataFrame, test: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    require_columns(train, TRAIN_REQUIRED, "IEEE-CIS train")
    require_columns(test, TRANSACTION_REQUIRED, "IEEE-CIS test")
    assert_no_identifier_overlap(train, test, "TransactionID")
    if "isFraud" in test.columns: raise ValueError("isFraud must not be present in the test feature frame")
    return train.copy(), test.copy()
