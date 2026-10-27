from decimal import Decimal

from experiments.ocr_phase9e3.cord_tax_diagnostic import (
    classify_tax_case,
    normalize_cord_amount,
)


def test_cord_amount_normalizer_accepts_only_documented_unambiguous_forms():
    assert normalize_cord_amount("Rp 1.234.567") == Decimal("1234567.00")
    assert normalize_cord_amount("1.234,56") == Decimal("1234.56")
    assert normalize_cord_amount("1234,56") == Decimal("1234.56")
    assert normalize_cord_amount("1,234.56") == Decimal("1234.56")
    assert normalize_cord_amount("1234.56") == Decimal("1234.56")
    assert normalize_cord_amount("₹1,00,000.00") is None
    assert normalize_cord_amount("1.23.456") is None
    assert normalize_cord_amount("Rp nonsense") is None


def test_tax_diagnostic_marks_reference_absent_from_ocr_as_unresolved_not_proven_ocr_error():
    category, flags = classify_tax_case(
        reference=Decimal("12.00"),
        recognized_text="TOTAL 212.00",
        tax_prediction=None,
        tax_candidates=[],
    )
    assert category == "reference_amount_not_visible_or_not_normalizable_in_ocr"
    assert flags["reference_amount_literal_match_in_ocr_text"] is False
    assert flags["exact_tax_prediction"] is False


def test_visible_reference_without_label_candidate_is_a_coverage_diagnostic():
    category, flags = classify_tax_case(
        reference=Decimal("12.00"),
        recognized_text="Tax 12,00 Total 112,00",
        tax_prediction=None,
        tax_candidates=[],
    )
    assert category == "amount_visible_but_no_tax_labeled_candidate"
    assert flags["reference_amount_literal_match_in_ocr_text"] is True
    assert flags["tax_labeled_candidate_present"] is False


def test_visible_reference_with_wrong_labeled_candidates_is_an_association_or_ranking_miss():
    category, flags = classify_tax_case(
        reference=Decimal("12.00"),
        recognized_text="TAX 12.00 GRAND TOTAL 112.00",
        tax_prediction="20.00",
        tax_candidates=[{"value": "20.00"}],
    )
    assert category == "amount_visible_but_tax_candidate_association_or_ranking_miss"
    assert flags["tax_labeled_candidate_present"] is True
    assert flags["exact_tax_labeled_candidate_present"] is False


def test_exact_labeled_candidate_not_selected_is_distinct_from_ocr_absence():
    category, flags = classify_tax_case(
        reference=Decimal("12.00"),
        recognized_text="Tax 12.00",
        tax_prediction="20.00",
        tax_candidates=[{"value": "12.00"}, {"value": "20.00"}],
    )
    assert category == "exact_labeled_candidate_not_selected"
    assert flags["exact_tax_labeled_candidate_present"] is True


def test_exact_selected_value_is_counted_and_processing_failures_are_retained():
    matched, matched_flags = classify_tax_case(
        reference=Decimal("12.00"),
        recognized_text="Tax 12.00",
        tax_prediction="12.00",
        tax_candidates=[{"value": "12.00"}],
    )
    failed, _ = classify_tax_case(
        reference=Decimal("12.00"),
        recognized_text="",
        tax_prediction=None,
        tax_candidates=[],
        failed=True,
    )
    assert matched == "exact_prediction_selected"
    assert matched_flags["exact_tax_prediction"] is True
    assert failed == "processing_or_recognition_failure"
