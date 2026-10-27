from datetime import date
from decimal import Decimal

import numpy as np
import pytest
from pydantic import ValidationError

from experiments.ocr_phase9d.adaptive import AdaptiveConfig, adaptive_preprocess_image
from experiments.ocr_phase9e3.india_invoice_schema import (
    Applicability,
    FieldEvidence,
    IndianInvoiceDraft,
    RuleApplicabilityContext,
)


def test_indian_invoice_draft_defaults_to_review_and_unknown_applicability():
    draft = IndianInvoiceDraft(document_id="fixture-01")
    assert draft.currency == "INR"
    assert draft.tax_treatment.value == "unknown"
    assert draft.human_review_required is True
    assert draft.applicability_facts.reviewer_confirmed is False
    assert draft.taxable_value is None
    assert draft.total_tax is None


def test_rule_context_requires_source_registry_version_and_never_assumes_applicability():
    context = RuleApplicabilityContext(rule_id="GST.TEST", source_registry_version="0.1.0")
    assert context.applicability is Applicability.UNKNOWN
    assert context.reviewer_confirmed is False
    assert context.effective_on is None


def test_field_absence_requires_explicit_human_evidence():
    evidence = FieldEvidence(state="confirmed_absent", source_kind="human_review", verified_by_human=True, page_number=1)
    assert evidence.state == "confirmed_absent"
    assert evidence.verified_by_human is True
    # The evidence type deliberately stores no raw OCR/document text.
    assert "raw_text" not in evidence.model_fields


def test_invoice_schema_rejects_non_inr_currency_and_unknown_fields():
    with pytest.raises(ValidationError):
        IndianInvoiceDraft(document_id="fixture-02", currency="IDR")
    with pytest.raises(ValidationError):
        IndianInvoiceDraft(document_id="fixture-03", invented_legal_flag=True)


def test_diagnostic_quality_toggle_preserves_exact_ocr_input_pixels():
    image = np.full((340, 180), 255, dtype=np.uint8)
    image[30:310:17, 20:160] = 0
    control = adaptive_preprocess_image(image, AdaptiveConfig(measure_quality_after=True))
    diagnostic_only_off = adaptive_preprocess_image(image, AdaptiveConfig(measure_quality_after=False))
    assert np.array_equal(control.processed_image, diagnostic_only_off.processed_image)
    assert control.quality_after is not None
    assert diagnostic_only_off.quality_after is None
    assert diagnostic_only_off.stage_latencies_ms["quality_assessment_after_ms"] == 0.0


def test_invoice_decimal_fields_accept_precise_decimal_values():
    draft = IndianInvoiceDraft(
        document_id="fixture-04",
        invoice_date=date(2026, 1, 2),
        taxable_value=Decimal("1000.01"),
        total_tax=Decimal("180.00"),
    )
    assert draft.taxable_value == Decimal("1000.01")
    assert draft.total_tax == Decimal("180.00")
