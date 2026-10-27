"""
Filesystem-backed store for processed datasets.

This foundation phase intentionally does NOT stand up PostgreSQL yet (that
is planned for a later integration stage). Instead, processed datasets are
persisted as CSV + a small JSON sidecar of metadata under `data/processed/`,
keyed by a generated dataset_id. This keeps the upload -> preprocess ->
retrieve flow fully real and testable today, and is a drop-in-replaceable
seam: swapping this module for a Postgres-backed repository later will not
require changing the API layer.
"""
import hashlib
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import pandas as pd

from app.config import Settings
from app.core.exceptions import DatasetNotFoundError
from app.logging_config import get_logger

logger = get_logger(__name__)


def _paths(settings: Settings, dataset_id: str) -> Dict[str, Path]:
    return {
        "csv": settings.PROCESSED_DIR / f"{dataset_id}.csv",
        "meta": settings.PROCESSED_DIR / f"{dataset_id}.meta.json",
    }


def save_dataset(
    df: pd.DataFrame,
    original_filename: str,
    settings: Settings,
    extra_meta: Dict[str, Any],
) -> Dict[str, Any]:
    dataset_id = uuid.uuid4().hex[:12]
    paths = _paths(settings, dataset_id)

    df.to_csv(paths["csv"], index=False)
    content_hash = hashlib.sha256(paths["csv"].read_bytes()).hexdigest()

    meta = {
        "dataset_id": dataset_id,
        "original_filename": original_filename,
        "uploaded_at": datetime.now(timezone.utc).isoformat(),
        "row_count": len(df),
        "columns": list(df.columns),
        "content_sha256": content_hash,
        **extra_meta,
    }
    paths["meta"].write_text(json.dumps(meta, indent=2), encoding="utf-8")

    logger.info("Saved dataset %s (%d rows) from '%s'", dataset_id, len(df), original_filename)
    return meta


def load_dataset_meta(dataset_id: str, settings: Settings) -> Dict[str, Any]:
    paths = _paths(settings, dataset_id)
    if not paths["meta"].exists():
        raise DatasetNotFoundError(f"No dataset found with id '{dataset_id}'.")
    return json.loads(paths["meta"].read_text(encoding="utf-8"))


def load_dataset_df(dataset_id: str, settings: Settings) -> pd.DataFrame:
    paths = _paths(settings, dataset_id)
    if not paths["csv"].exists():
        raise DatasetNotFoundError(f"No dataset found with id '{dataset_id}'.")
    return pd.read_csv(paths["csv"], parse_dates=["transaction_date"])


def list_datasets(settings: Settings) -> List[Dict[str, Any]]:
    metas = []
    for meta_file in sorted(settings.PROCESSED_DIR.glob("*.meta.json")):
        metas.append(json.loads(meta_file.read_text(encoding="utf-8")))
    return metas


def content_sha256(dataset_id: str, settings: Settings) -> str:
    """Fingerprint of the cleaned dataset (part of every audit cache key).

    Computed from the stored CSV each time, so an edited file can never be
    mistaken for the original even if its metadata was not updated.
    """
    paths = _paths(settings, dataset_id)
    if not paths["csv"].exists():
        raise DatasetNotFoundError(f"No dataset found with id '{dataset_id}'.")
    return hashlib.sha256(paths["csv"].read_bytes()).hexdigest()


def list_for_organisation(organization_id: str, settings: Settings) -> List[Dict[str, Any]]:
    return [m for m in list_datasets(settings) if m.get("organization_id") == organization_id]
