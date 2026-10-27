"""Schemas for stored audit results and API payloads (validated before persistence)."""
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

Severity = Literal["HIGH", "MEDIUM", "LOW"]
FindingStatus = Literal["confirmed", "needs_review", "inconclusive", "not_applicable"]
ReviewStatus = Literal["open", "resolved", "accepted", "needs_evidence", "dismissed"]


class Evidence(BaseModel):
    kind: Literal["observed", "calculated", "retrieved", "ai_interpretation"]
    label: str
    value: Any
    source: Optional[Dict[str, Any]] = None


class TransactionRef(BaseModel):
    model_config = ConfigDict(extra="allow")
    row_id: int
    date: Optional[str] = None
    description: str = ""
    amount: float
    category: str = ""


class Finding(BaseModel):
    finding_id: str
    rule_id: str
    rule_name: str
    criterion: str
    category: str
    title: str = Field(min_length=3)
    explanation: str
    severity: Severity
    severity_meaning: str
    status: FindingStatus
    confidence: Literal["high", "medium", "low"]
    confidence_reason: str
    reasoning: str
    recommended_action: str
    evidence: List[Evidence] = Field(min_length=1)
    source_refs: List[Dict[str, Any]]
    amount: Optional[float] = None
    date: Optional[str] = None
    transactions: List[TransactionRef] = []
    ai: Optional[Dict[str, Any]] = None
    rule_hits: List[str] = []


class AISummary(BaseModel):
    text: str
    priorities: List[Dict[str, Any]]
    provider: str
    model: Optional[str]
    prompt_version: str


class Summary(BaseModel):
    text: str
    ai: Optional[AISummary] = None


class AuditResult(BaseModel):
    model_config = ConfigDict(extra="allow")
    schema_version: str
    dataset: Dict[str, Any]
    scope: Dict[str, Any]
    versions: Dict[str, Any]
    outcome: Dict[str, str]
    counts: Dict[str, Any]
    risk: Dict[str, Any]
    financials: Dict[str, Any]
    checks: List[Dict[str, Any]]
    findings: List[Finding]
    summary: Summary
    limitations: List[str]


class AuditRequest(BaseModel):
    supporting_documents: bool = False
    policy_checks: bool = True
    document_threshold: Optional[float] = Field(default=None, gt=0, le=1e12)
    regenerate: bool = False


class ReviewUpdate(BaseModel):
    status: ReviewStatus
    comment: Optional[str] = Field(default=None, max_length=2000)


# ---------------------------------------------------------------------------
# workspace API payloads
# ---------------------------------------------------------------------------

DateStr = Optional[str]


class AuditConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    large_multiple: Optional[float] = Field(default=None, ge=2, le=100)
    large_min_amount: Optional[float] = Field(default=None, ge=0, le=1e12)
    duplicate_window_days: Optional[int] = Field(default=None, ge=0, le=90)
    duplicate_min_amount: Optional[float] = Field(default=None, ge=0, le=1e12)
    document_threshold: Optional[float] = Field(default=None, ge=0, le=1e12)
    supporting_documents: Optional[bool] = None
    round_amount_check: Optional[bool] = None
    round_amount_min: Optional[float] = Field(default=None, ge=1000, le=1e12)
    policy_checks: Optional[bool] = None
    fcas_check: Optional[bool] = None


class AuditCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    period_start: DateStr = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    period_end: DateStr = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    dataset_id: Optional[str] = Field(default=None, pattern=r"^[0-9a-f]{12}$")
    config: Optional[AuditConfig] = None


class AuditUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    period_start: DateStr = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    period_end: DateStr = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    dataset_id: Optional[str] = Field(default=None, pattern=r"^[0-9a-f]{12}$")
    config: Optional[AuditConfig] = None
    archived: Optional[bool] = None
    clear_period: bool = False


class RunRequest(BaseModel):
    regenerate: bool = False


class ReviewAction(BaseModel):
    action: Literal["mark_reviewed", "confirm", "dismiss", "inconclusive", "needs_evidence", "corrective_action", "reopen", "comment"]
    comment: Optional[str] = Field(default=None, max_length=2000)
    corrective_action: Optional[str] = Field(default=None, max_length=2000)


class ImportValidateRequest(BaseModel):
    mapping: Dict[str, Optional[str]]
    options: Dict[str, Any] = {}


class ImportCommitRequest(BaseModel):
    acknowledge_rejections: bool = False


class PolicyRuleDecision(BaseModel):
    decision: Literal["approve", "reject", "reopen"]
    note: Optional[str] = Field(default=None, max_length=1000)


class PolicyRuleRevision(BaseModel):
    lower_amount: float = Field(ge=0, le=1e13)
    upper_amount: Optional[float] = Field(default=None, ge=0, le=1e13)
    requirement: Optional[str] = Field(default=None, max_length=500)
    note: Optional[str] = Field(default=None, max_length=1000)


class ReportCreate(BaseModel):
    run_id: Optional[str] = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    title: Optional[str] = Field(default=None, max_length=200)


class AssistantAsk(BaseModel):
    conversation_id: Optional[str] = Field(default=None, pattern=r"^[0-9a-f]{16}$")
    message: str = Field(min_length=1, max_length=2000)
    page: Optional[str] = Field(default=None, max_length=40)
    audit_id: Optional[str] = Field(default=None, pattern=r"^[0-9a-f]{16}$")
    finding_id: Optional[str] = Field(default=None, max_length=120)
    row_id: Optional[int] = Field(default=None, ge=1)
