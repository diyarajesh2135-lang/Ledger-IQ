"""Draft-only Indian invoice data contracts for Phase 9E.3 experiments.

These types are not imported by production routes. They record OCR candidates
and explicit reviewer-provided context; they do not calculate tax or decide
whether a statutory rule applies.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Applicability(str, Enum):
    UNKNOWN = "unknown"
    CONFIRMED_APPLICABLE = "confirmed_applicable"
    CONFIRMED_NOT_APPLICABLE = "confirmed_not_applicable"


class TaxTreatment(str, Enum):
    UNKNOWN = "unknown"
    INTRA_STATE = "intra_state"
    INTER_STATE = "inter_state"


class EntityKind(str, Enum):
    UNKNOWN = "unknown"
    COMPANY = "company"
    LLP = "llp"
    PARTNERSHIP = "partnership"
    PROPRIETORSHIP = "proprietorship"
    OTHER = "other"


class GSTRegistrationStatus(str, Enum):
    UNKNOWN = "unknown"
    REGISTERED = "registered"
    NOT_REGISTERED = "not_registered"


class AccountingFramework(str, Enum):
    UNKNOWN = "unknown"
    IND_AS = "ind_as"
    ACCOUNTING_STANDARDS = "accounting_standards"
    OTHER = "other"


class FieldEvidence(BaseModel):
    """Non-text evidence pointer; OCR absence is not proof of document absence."""

    model_config = ConfigDict(extra="forbid")

    state: Literal["observed", "confirmed_absent", "unreadable", "unknown"] = "unknown"
    source_kind: Literal["ocr", "human_review", "imported_metadata"] = "ocr"
    page_number: int | None = Field(default=None, ge=1)
    bounding_box_normalized: tuple[float, float, float, float] | None = None
    ocr_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    verified_by_human: bool = False
    evidence_reference: str | None = None


class ApplicabilityFacts(BaseModel):
    """Context facts are inputs for professional review, not inferred by OCR."""

    model_config = ConfigDict(extra="forbid")

    entity_kind: EntityKind = EntityKind.UNKNOWN
    gst_registration_status: GSTRegistrationStatus = GSTRegistrationStatus.UNKNOWN
    transaction_type: str = "unknown"
    supply_tax_treatment: TaxTreatment = TaxTreatment.UNKNOWN
    place_of_supply_state_code: str | None = None
    tax_period_start: date | None = None
    tax_period_end: date | None = None
    turnover_amount: Decimal | None = None
    turnover_period_start: date | None = None
    turnover_period_end: date | None = None
    accounting_framework: AccountingFramework = AccountingFramework.UNKNOWN
    reviewer_confirmed: bool = False
    source_references: list[str] = Field(default_factory=list)
    review_note: str | None = None


class IndianInvoiceLineItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: str | None = None
    hsn_or_sac: str | None = None
    quantity: Decimal | None = None
    unit: str | None = None
    unit_price: Decimal | None = None
    taxable_value: Decimal | None = None
    # Stored only when read from/reviewed against the source document. No rate
    # catalogue, permitted-rate list, or rate calculation is implemented.
    tax_rate_percent: Decimal | None = None
    tax_amount: Decimal | None = None


class RuleApplicabilityContext(BaseModel):
    """A versioned rule decision supplied by a qualified human reviewer."""

    model_config = ConfigDict(extra="forbid")

    rule_id: str
    source_registry_version: str
    applicability: Applicability = Applicability.UNKNOWN
    effective_on: date | None = None
    reviewer_confirmed: bool = False
    basis_note: str | None = None
    exceptional_or_special_case: bool | None = None


class IndianInvoiceDraft(BaseModel):
    """Structured OCR/review draft; absence never implies legal non-compliance."""

    model_config = ConfigDict(extra="forbid")

    record_type: Literal["india_invoice_draft"] = "india_invoice_draft"
    document_id: str
    document_kind: Literal["tax_invoice", "bill_of_supply", "credit_note", "debit_note", "other", "unknown"] = "unknown"
    currency: Literal["INR"] = "INR"
    supplier_name: str | None = None
    supplier_address: str | None = None
    supplier_gstin: str | None = None
    recipient_name: str | None = None
    recipient_address: str | None = None
    recipient_gstin: str | None = None
    invoice_number: str | None = None
    invoice_date: date | None = None
    place_of_supply_state_code: str | None = None
    subtotal_basis: Literal["before_discount", "after_discount", "unknown"] = "unknown"
    hsn_or_sac: str | None = None
    line_items: list[IndianInvoiceLineItem] = Field(default_factory=list)
    taxable_value: Decimal | None = None
    discount_amount: Decimal | None = None
    cgst: Decimal | None = None
    sgst: Decimal | None = None
    utgst: Decimal | None = None
    igst: Decimal | None = None
    cess: Decimal | None = None
    total_tax: Decimal | None = None
    other_charges: Decimal | None = None
    round_off: Decimal | None = None
    total_amount: Decimal | None = None
    tax_treatment: TaxTreatment = TaxTreatment.UNKNOWN
    tax_treatment_reviewer_confirmed: bool = False
    applicability_contexts: list[RuleApplicabilityContext] = Field(default_factory=list)
    applicability_facts: ApplicabilityFacts = Field(default_factory=ApplicabilityFacts)
    field_evidence: dict[str, FieldEvidence] = Field(default_factory=dict)
    source_document_hash: str | None = None
    human_review_required: bool = True
    review_reasons: list[str] = Field(default_factory=list)
