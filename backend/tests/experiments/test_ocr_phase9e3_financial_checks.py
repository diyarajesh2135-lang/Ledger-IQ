from decimal import Decimal

from experiments.ocr_phase9e3.financial_checks import reconcile_invoice_amounts, sum_tax_components


D = Decimal


def test_tax_component_sum_never_assumes_unseen_components_are_zero():
    result = sum_tax_components({"cgst": D("9.00"), "sgst": D("9.00"), "igst": None})
    assert result.status == "inconclusive"
    assert "igst" in result.missing_inputs


def test_tax_component_sum_uses_only_explicitly_confirmed_zero_components():
    result = sum_tax_components(
        {"cgst": D("9.00"), "sgst": D("9.00"), "utgst": None, "igst": None, "cess": None},
        confirmed_zero=frozenset({"utgst", "igst", "cess"}),
    )
    assert result.status == "component_sum_available"
    assert result.expected_amount == D("18.00")
    assert "no tax treatment" in result.explanation


def test_reconciliation_with_discount_before_subtotal_tax_and_charges():
    result = reconcile_invoice_amounts(
        subtotal=D("1000.00"), total_tax=D("180.00"), total_amount=D("1185.00"),
        subtotal_basis="before_discount", discount_amount=D("20.00"),
        other_charges=D("25.00"), round_off=D("0.00"), tolerance=D("0.00"),
    )
    assert result.status == "arithmetically_consistent"
    assert result.expected_amount == D("1185.00")


def test_unknown_discount_presence_is_inconclusive_even_if_equation_seems_plausible():
    result = reconcile_invoice_amounts(
        subtotal=D("1000.00"), total_tax=D("180.00"), total_amount=D("1180.00"),
        subtotal_basis="after_discount", other_charges=D("0.00"), round_off=D("0.00"),
        tolerance=D("0.00"),
    )
    assert result.status == "inconclusive"
    assert "discount_amount" in result.missing_inputs


def test_unknown_subtotal_basis_is_inconclusive_and_not_silently_guessed():
    result = reconcile_invoice_amounts(
        subtotal=D("1000.00"), total_tax=D("180.00"), total_amount=D("1180.00"),
        subtotal_basis="unknown", discount_amount=D("0.00"), other_charges=D("0.00"),
        round_off=D("0.00"), tolerance=D("0.00"),
    )
    assert result.status == "inconclusive"
    assert result.missing_inputs == ("subtotal_basis",)


def test_credit_note_negative_values_are_preserved_for_arithmetic_review():
    result = reconcile_invoice_amounts(
        subtotal=D("-100.00"), total_tax=D("-18.00"), total_amount=D("-118.00"),
        subtotal_basis="after_discount", discount_amount=D("0.00"),
        other_charges=D("0.00"), round_off=D("0.00"), tolerance=D("0.00"),
    )
    assert result.status == "arithmetically_consistent"
    assert result.expected_amount == D("-118.00")


def test_rounding_tolerance_is_explicit_and_does_not_change_the_amount():
    result = reconcile_invoice_amounts(
        subtotal=D("10.00"), total_tax=D("1.80"), total_amount=D("11.81"),
        subtotal_basis="after_discount", discount_amount=D("0.00"),
        other_charges=D("0.00"), round_off=D("0.00"), tolerance=D("0.01"),
    )
    assert result.status == "arithmetically_consistent"
    assert result.difference == D("0.01")
