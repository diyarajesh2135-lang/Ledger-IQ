"""
Pydantic schemas: the data contracts for every API request/response.

Keeping these separate from ORM/DB models (which will be introduced when
PostgreSQL is wired up in a later stage) keeps the API contract stable even
if internal storage changes.
"""
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Health check
# ---------------------------------------------------------------------------
class HealthResponse(BaseModel):
    status: str = Field(..., examples=["ok"])
    app_name: str
    version: str
    environment: str
    timestamp: datetime


# ---------------------------------------------------------------------------
# Transaction domain model
# ---------------------------------------------------------------------------
class TransactionType(str, Enum):
    DEBIT = "debit"
    CREDIT = "credit"
    UNKNOWN = "unknown"


class Transaction(BaseModel):
    """Canonical, cleaned representation of one financial transaction row."""

    row_id: int
    transaction_date: Optional[datetime] = None
    description: str = ""
    amount: float
    transaction_type: TransactionType = TransactionType.UNKNOWN
    category: Optional[str] = None
    account: Optional[str] = None
    balance: Optional[float] = None
    reference_number: Optional[str] = None
    currency: str = "INR"

    # Derived / preprocessing-added fields, useful for downstream analytics
    year: Optional[int] = None
    month: Optional[int] = None
    day_of_week: Optional[str] = None
    is_weekend: Optional[bool] = None


# ---------------------------------------------------------------------------
# Data quality reporting
# ---------------------------------------------------------------------------
class ColumnMapping(BaseModel):
    """Which source column was mapped to which canonical field, if any."""

    canonical_field: str
    source_column: Optional[str] = None
    matched: bool = False


class DataQualityIssue(BaseModel):
    issue_type: str
    description: str
    affected_rows: int = 0


class DataQualityReport(BaseModel):
    total_rows_received: int
    total_rows_after_cleaning: int
    duplicate_rows_removed: int
    rows_with_missing_amount: int
    rows_with_missing_date: int
    rows_with_unparseable_date: int
    column_mappings: List[ColumnMapping]
    issues: List[DataQualityIssue]


# ---------------------------------------------------------------------------
# Upload endpoint response
# ---------------------------------------------------------------------------
class UploadResponse(BaseModel):
    dataset_id: str
    original_filename: str
    file_type: str
    uploaded_at: datetime
    quality_report: DataQualityReport
    preview: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="First few cleaned rows, for quick client-side sanity checking.",
    )
    processed_file_path: str


class DatasetSummaryResponse(BaseModel):
    dataset_id: str
    original_filename: str
    uploaded_at: datetime
    row_count: int
    columns: List[str]
    preview: List[Dict[str, Any]]
    quality_report: Optional[Dict[str, Any]] = None
    uploaded_by: Optional[str] = None


# ---------------------------------------------------------------------------
# Transaction classification
# ---------------------------------------------------------------------------
class ClassifiedTransaction(BaseModel):
    row_id: int
    transaction_date: Optional[str] = None
    description: str
    amount: float
    transaction_type: str
    predicted_category: str
    classification_confidence: Optional[float] = None


class ClassificationResponse(BaseModel):
    dataset_id: str
    total_transactions: int
    category_breakdown: Dict[str, Dict[str, float]]
    transactions: List[ClassifiedTransaction]


# ---------------------------------------------------------------------------
# Anomaly detection
# ---------------------------------------------------------------------------
class AnomalyTransaction(BaseModel):
    row_id: int
    transaction_date: Optional[str] = None
    description: str
    amount: float
    predicted_category: Optional[str] = None
    is_anomaly: bool
    anomaly_score: float
    anomaly_reasons: List[str] = Field(default_factory=list)


class AnomalyDetectionResponse(BaseModel):
    dataset_id: str
    total_transactions: int
    total_anomalies: int
    anomaly_rate: float
    method: str
    transactions: List[AnomalyTransaction]


# ---------------------------------------------------------------------------
# Financial analytics
# ---------------------------------------------------------------------------
class MonthlyTrendPoint(BaseModel):
    month: str
    inflow: float
    outflow: float
    net: float
    transaction_count: int


class TransactionSummary(BaseModel):
    row_id: Optional[int] = None
    description: str
    amount: float
    transaction_date: Optional[str] = None
    category: Optional[str] = None


class AnalyticsResponse(BaseModel):
    dataset_id: str
    total_transactions: int
    total_inflow: float
    total_outflow: float
    net_cash_flow: float
    average_transaction_value: float
    largest_inflow: Optional[TransactionSummary] = None
    largest_outflow: Optional[TransactionSummary] = None
    income_expense_breakdown: Dict[str, Dict[str, float]]
    monthly_trend: List[MonthlyTrendPoint]
    operating_expense_total: float


# ---------------------------------------------------------------------------
# Risk assessment
# ---------------------------------------------------------------------------
class RiskFactor(BaseModel):
    factor: str
    points: float
    detail: str


class RiskAssessmentResponse(BaseModel):
    dataset_id: str
    risk_score: float
    risk_level: str
    contributing_factors: List[RiskFactor]
    explanation: str


# ---------------------------------------------------------------------------
# CA recommendations
# ---------------------------------------------------------------------------
class Recommendation(BaseModel):
    priority: str
    issue: str
    recommendation: str
    reason: str


class RecommendationsResponse(BaseModel):
    dataset_id: str
    total_recommendations: int
    recommendations: List[Recommendation]


# ---------------------------------------------------------------------------
# End-to-end pipeline
# ---------------------------------------------------------------------------
class FullAnalysisResponse(BaseModel):
    dataset_id: str
    original_filename: str
    total_transactions: int
    classification: ClassificationResponse
    anomaly_detection: AnomalyDetectionResponse
    analytics: AnalyticsResponse
    risk_assessment: RiskAssessmentResponse
    recommendations: RecommendationsResponse
