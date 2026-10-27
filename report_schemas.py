"""Report-ready schemas for financial and audit exports."""
from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class EvidenceReference(BaseModel):
    evidence_type: str
    source_id: Optional[str] = None
    chunk_id: Optional[str] = None
    similarity: Optional[float] = None
    details: Dict[str, Any] = Field(default_factory=dict)


class FinancialSummary(BaseModel):
    reporting_period_start: Optional[str] = None
    reporting_period_end: Optional[str] = None
    total_transactions: int
    total_income: float
    total_expenses: float
    net_cash_flow: float
    average_transaction_value: float
    major_indicators: Dict[str, Any] = Field(default_factory=dict)


class TransactionOverview(BaseModel):
    transaction_count: int
    category_totals: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    income_transaction_count: int
    expense_transaction_count: int
    largest_transactions: List[Dict[str, Any]] = Field(default_factory=list)


class AnomalySummary(BaseModel):
    anomaly_count: int
    anomaly_rate: float
    severity_counts: Dict[str, int] = Field(default_factory=dict)
    important_transactions: List[Dict[str, Any]] = Field(default_factory=list)
    explanations: List[Dict[str, Any]] = Field(default_factory=list)


class RiskSummary(BaseModel):
    risk_score: float
    risk_level: str
    factors: List[Dict[str, Any]] = Field(default_factory=list)
    explanation: Optional[str] = None
    xai_explanation: Optional[Dict[str, Any]] = None


class FinancialReport(BaseModel):
    report_id: str
    dataset_id: str
    original_filename: Optional[str] = None
    generated_at: datetime
    executive_summary: FinancialSummary
    transaction_overview: TransactionOverview
    anomaly_summary: AnomalySummary
    risk_summary: RiskSummary
    recommendations: List[Dict[str, Any]] = Field(default_factory=list)
    evidence_references: List[EvidenceReference] = Field(default_factory=list)
    disclaimer: str = "The system provides decision support and does not replace professional accounting or audit judgment."


class AuditReportOverview(BaseModel):
    total_transactions_reviewed: int
    total_findings: int
    findings_requiring_review: int
    findings_by_type: Dict[str, int] = Field(default_factory=dict)
    findings_by_priority: Dict[str, int] = Field(default_factory=dict)


class AuditReportFinding(BaseModel):
    finding_id: str
    transaction_id: Optional[int] = None
    invoice_id: Optional[str] = None
    finding_type: str
    severity: str
    priority: str
    status: str
    title: str
    description: str
    explanation: str
    recommended_action: str
    priority_reasons: List[str] = Field(default_factory=list)
    evidence: List[EvidenceReference] = Field(default_factory=list)
    review: Dict[str, Any] = Field(default_factory=dict)


class AuditReport(BaseModel):
    report_id: str
    dataset_id: str
    generated_at: datetime
    overview: AuditReportOverview
    findings: List[AuditReportFinding] = Field(default_factory=list)
    policy_reviews: List[Dict[str, Any]] = Field(default_factory=list)
    disclaimer: str = "The system provides decision support and does not replace professional accounting or audit judgment."
