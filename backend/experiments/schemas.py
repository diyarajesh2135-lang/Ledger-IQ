"""Canonical schemas for reproducible Phase 9A experiments.

These types are deliberately separate from the production API schemas. Source
records, normalized records, experiment features, labels, predictions, and
metrics must not be conflated.
"""
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional


CANONICAL_TRANSACTION_COLUMNS = [
    "source_dataset", "source_row_id", "transaction_id", "product_id",
    "transaction_date", "description", "quantity", "unit_price",
    "transaction_amount", "customer_id", "country", "currency",
    "is_cancellation", "is_return", "source_quantity", "source_unit_price",
]


@dataclass
class AdapterResult:
    data: Any
    quality: Dict[str, Any]
    transformations: List[str]
    warnings: List[str] = field(default_factory=list)


@dataclass
class DatasetManifest:
    dataset_name: str
    source_url: str
    retrieval_date: Optional[str]
    license_or_access: str
    source_files: List[str]
    expected_columns: List[str]
    verified_row_count: Optional[int]
    verified_column_count: Optional[int]
    target_labels: Dict[str, str]
    preprocessing_operations: List[str]
    excluded_records: Dict[str, int]
    missing_value_statistics: Dict[str, int]
    duplicate_statistics: Dict[str, int]
    split_strategy: str
    random_seed: Optional[int]
    evaluation_metrics: List[str]
    known_limitations: List[str]
    status: str = "planned"
    notes: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def now_date(cls) -> str:
        return datetime.now(timezone.utc).date().isoformat()
