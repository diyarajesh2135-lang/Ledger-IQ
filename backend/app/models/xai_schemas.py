"""Pydantic contracts for Phase 4 explainability responses."""
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class XAIRequest(BaseModel):
    transaction_id: int = Field(..., description="Canonical row_id of the transaction to explain")


class ClassificationFactor(BaseModel):
    feature: str
    feature_value: Any = None
    shap_value: Optional[float] = None
    contribution: Optional[float] = None
    direction: str
    evidence_type: str = "model"


class ClassificationExplanation(BaseModel):
    dataset_id: str
    transaction_id: int
    prediction: str
    confidence: Optional[float] = None
    top_positive_factors: List[ClassificationFactor] = Field(default_factory=list)
    top_negative_factors: List[ClassificationFactor] = Field(default_factory=list)
    explanation: str
    limitation: Optional[str] = None


class AnomalyFactor(BaseModel):
    feature: str
    value: Any = None
    reason: str
    contribution: Optional[float] = None
    evidence_type: str = "statistical_rule"


class AnomalyExplanation(BaseModel):
    dataset_id: str
    transaction_id: int
    is_anomaly: bool
    severity: str
    anomaly_score: float
    factors: List[AnomalyFactor] = Field(default_factory=list)
    human_explanation: str
    limitation: Optional[str] = None


class RiskExplanationFactor(BaseModel):
    factor: str
    value: Any = None
    points: float
    direction: str
    explanation: str
    evidence_type: str = "rule_based"


class RiskExplanation(BaseModel):
    dataset_id: str
    risk_score: float
    risk_level: str
    factors: List[RiskExplanationFactor] = Field(default_factory=list)
    summary: str
    limitation: Optional[str] = None


class XAIErrorResponse(BaseModel):
    error: str
    message: str
    details: Dict[str, Any] = Field(default_factory=dict)


class ClassificationExplainRequest(XAIRequest):
    pass


class AnomalyExplainRequest(XAIRequest):
    pass
