from decimal import Decimal

import pytest

from experiments.ocr_phase9e3.indian_financials import parse_money, select_monetary_candidate


@pytest.mark.parametrize(
    "raw,expected,grouping",
    [
        ("₹ 12,34,567.89", "1234567.89", "indian"),
        ("Rs. 1,23,456.78", "123456.78", "indian"),
        ("INR 1,234.50", "1234.50", "common_three_digit_group"),
        ("12,34,567", "1234567", "indian"),
        ("1234567.8", "1234567.8", "ungrouped"),
        ("(₹ 1,234.50)", "-1234.50", "common_three_digit_group"),
        ("-1,234.50 INR", "-1234.50", "common_three_digit_group"),
    ],
)
def test_indian_money_parser_accepts_supported_values_exactly(raw, expected, grouping):
    result = parse_money(raw, default_currency="INR")
    assert result.amount == Decimal(expected)
    assert result.currency == "INR"
    assert result.grouping == grouping
    assert result.status == "valid"
    assert result.needs_human_review is False


def test_non_indian_western_grouping_is_parsed_but_flagged_for_review():
    result = parse_money("INR 1,234,567.89", default_currency="INR")
    assert result.amount == Decimal("1234567.89")
    assert result.grouping == "western_non_indian"
    assert result.status == "valid_needs_review"
    assert result.needs_human_review is True


def test_explicit_foreign_currency_is_not_silently_relabelled_as_inr():
    result = parse_money("USD 1,234.50", default_currency="INR")
    assert result.amount == Decimal("1234.50")
    assert result.currency == "USD"
    assert result.needs_human_review is True


def test_bare_dollar_symbol_requires_review():
    result = parse_money("$1,234.50", default_currency="INR")
    assert result.amount == Decimal("1234.50")
    assert result.currency == "USD"
    assert result.needs_human_review is True


@pytest.mark.parametrize(
    "raw",
    [
        "1,23,45",             # malformed grouping
        "12,34,56.789",        # unsupported fractional precision
        "1.234,50",            # unsupported decimal-comma convention
        "1,000,00",            # malformed mixed grouping
        "INR USD 123.00",      # conflicting currency markers
        "( -123.00 )",         # conflicting sign conventions
        "1 23 456.00",         # unsupported embedded-space grouping
        "NaN",
        "Infinity",
        "1000000000001.00",
    ],
)
def test_invalid_or_ambiguous_money_is_never_guessed(raw):
    result = parse_money(raw)
    assert result.amount is None
    assert result.needs_human_review is True


def test_missing_and_wrong_type_are_explicit():
    assert parse_money("").status == "missing"
    assert parse_money(None).status == "invalid_type"


def test_locale_is_explicit_and_unknown_locale_is_not_guessed():
    result = parse_money("1.234,50", locale="de-DE")
    assert result.amount is None
    assert result.status == "unsupported_locale"


@pytest.mark.parametrize("raw", ["₹ 1,OOO.00", "1.23S", "₹ 1O0", "₹ 1,00?.00"])
def test_ocr_character_confusions_are_not_silently_corrected(raw):
    result = parse_money(raw)
    assert result.amount is None
    assert result.needs_human_review is True


def test_missing_monetary_candidate_is_explicit():
    result = select_monetary_candidate([], expected_label="tax")
    assert result.amount is None
    assert result.status == "missing_candidate"
    assert result.needs_human_review is True


def test_duplicate_identical_monetary_candidates_require_review():
    result = select_monetary_candidate(
        [
            {"label": "Tax", "raw_value": "₹ 180.00"},
            {"label": "tax", "raw_value": "180.00"},
        ],
        expected_label="tax",
    )
    assert result.amount == Decimal("180.00")
    assert result.status == "duplicate_or_partially_invalid_candidates"
    assert result.candidate_count == 2
    assert result.needs_human_review is True


def test_conflicting_monetary_candidates_are_inconclusive():
    result = select_monetary_candidate(
        [
            {"label": "tax", "raw_value": "₹ 180.00"},
            {"label": "tax", "raw_value": "₹ 18.00"},
        ],
        expected_label="tax",
    )
    assert result.amount is None
    assert result.status == "conflicting_candidates"
    assert result.needs_human_review is True


def test_nonmatching_labels_are_not_used_as_runtime_candidates():
    result = select_monetary_candidate(
        [{"label": "total", "raw_value": "₹ 1180.00"}],
        expected_label="tax",
    )
    assert result.amount is None
    assert result.status == "missing_candidate"
