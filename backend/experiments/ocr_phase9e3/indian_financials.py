"""Conservative locale-aware financial parsing for isolated Phase 9E.3 tests.

This is not a tax calculator or production parser. It accepts ungrouped and
Indian-grouped amounts, recognizes a small explicit currency-token set, and
marks non-Indian grouping or symbolic ambiguity for human review. It never
silently rounds more than two fractional digits.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import re
import unicodedata


_MAX_AMOUNT = Decimal("1000000000000")
_INDIAN_GROUPED = re.compile(r"^\d{1,2}(?:,\d{2})*,\d{3}(?:\.\d{1,2})?$")
_WESTERN_GROUPED = re.compile(r"^\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?$")
_UNGROUPED = re.compile(r"^\d+(?:\.\d{1,2})?$")
_CURRENCY_TOKENS = (
    (re.compile(r"^INR\b", re.I), "INR", False),
    (re.compile(r"^₹"), "INR", False),
    (re.compile(r"^Rs(?:\.|\b)", re.I), "INR", False),
    (re.compile(r"^US\$"), "USD", False),
    (re.compile(r"^USD\b", re.I), "USD", False),
    (re.compile(r"^\$"), "USD", True),
    (re.compile(r"^EUR\b", re.I), "EUR", False),
    (re.compile(r"^€"), "EUR", False),
    (re.compile(r"^GBP\b", re.I), "GBP", False),
    (re.compile(r"^£"), "GBP", False),
)
_CURRENCY_SUFFIX = re.compile(r"\s+(INR|USD|EUR|GBP)$", re.I)


@dataclass(frozen=True)
class ParsedMoney:
    """Parsed amount without retaining the input string or any document data."""

    amount: Decimal | None
    currency: str | None
    grouping: str | None
    status: str
    needs_human_review: bool


@dataclass(frozen=True)
class CandidateSelection:
    """A privacy-minimal summary of label-matched monetary candidates."""

    amount: Decimal | None
    currency: str | None
    status: str
    needs_human_review: bool
    candidate_count: int
    valid_candidate_count: int


def _currency_prefix(text: str) -> tuple[str, str | None, bool, bool]:
    matches = []
    for pattern, currency, ambiguous_symbol in _CURRENCY_TOKENS:
        match = pattern.match(text)
        if match:
            matches.append((match, currency, ambiguous_symbol))
    if not matches:
        return text, None, False, False
    # Longest token first avoids treating US$ as a bare dollar symbol.
    match, currency, ambiguous = max(matches, key=lambda item: len(item[0].group(0)))
    return text[match.end():].strip(), currency, ambiguous, True


def parse_money(
    raw: object,
    *,
    default_currency: str = "INR",
    locale: str = "en-IN",
) -> ParsedMoney:
    """Parse a single amount conservatively; invalid/ambiguous input returns no value.

    Supported grouping: Indian groups (e.g. ``12,34,567.89``), common single
    three-digit grouping (e.g. ``1,234.50``), and ungrouped values. A fully
    western multi-group value such as ``1,234,567.89`` is returned but flagged
    for review under ``en-IN``. European decimal-comma formats are not guessed.
    ``default_currency`` is explicit caller context, not inferred from digits.
    """
    if not isinstance(raw, str):
        return ParsedMoney(None, None, None, "invalid_type", True)
    if locale != "en-IN":
        return ParsedMoney(None, None, None, "unsupported_locale", True)
    currency_default = str(default_currency).upper()
    if currency_default not in {"INR", "USD", "EUR", "GBP"}:
        return ParsedMoney(None, None, None, "unsupported_default_currency", True)

    text = unicodedata.normalize("NFKC", raw).replace("\u00a0", " ").strip()
    if not text:
        return ParsedMoney(None, None, None, "missing", True)

    negative_parentheses = text.startswith("(") and text.endswith(")")
    if text.startswith("(") != text.endswith(")"):
        return ParsedMoney(None, None, None, "unbalanced_parentheses", True)
    if negative_parentheses:
        text = text[1:-1].strip()

    sign = 1
    if text.startswith(("-", "+")):
        sign = -1 if text[0] == "-" else 1
        text = text[1:].strip()
        if negative_parentheses and sign < 0:
            return ParsedMoney(None, None, None, "conflicting_signs", True)
    if negative_parentheses:
        sign = -1

    without_prefix, prefix_currency, ambiguous_symbol, had_prefix = _currency_prefix(text)
    text = without_prefix
    suffix_match = _CURRENCY_SUFFIX.search(text)
    suffix_currency = suffix_match.group(1).upper() if suffix_match else None
    if suffix_match:
        text = text[:suffix_match.start()].strip()
    if prefix_currency and suffix_currency and prefix_currency != suffix_currency:
        return ParsedMoney(None, None, None, "conflicting_currency_markers", True)
    currency = prefix_currency or suffix_currency or currency_default
    if currency != currency_default and (prefix_currency or suffix_currency):
        # A non-INR currency can be parsed, but remains out of this India-first
        # rule prototype's supported evaluation scope.
        currency_review = True
    else:
        currency_review = False

    if not text or not (text.isascii() and ("," in text or "." in text or text.isdigit())):
        return ParsedMoney(None, currency, None, "invalid_characters", True)

    indian = bool(_INDIAN_GROUPED.fullmatch(text))
    western = bool(_WESTERN_GROUPED.fullmatch(text))
    ungrouped = bool(_UNGROUPED.fullmatch(text))
    if not (indian or western or ungrouped):
        return ParsedMoney(None, currency, None, "invalid_or_ambiguous_grouping", True)

    if ungrouped:
        grouping = "ungrouped"
        review = False
        normalized = text
    elif indian and western:
        # Single comma + three trailing digits has identical interpretation.
        grouping = "common_three_digit_group"
        review = False
        normalized = text.replace(",", "")
    elif indian:
        grouping = "indian"
        review = False
        normalized = text.replace(",", "")
    else:
        grouping = "western_non_indian"
        review = True
        normalized = text.replace(",", "")

    try:
        amount = Decimal(normalized) * sign
    except InvalidOperation:
        return ParsedMoney(None, currency, grouping, "invalid_decimal", True)
    if not amount.is_finite() or abs(amount) > _MAX_AMOUNT:
        return ParsedMoney(None, currency, grouping, "out_of_range", True)
    if amount.as_tuple().exponent < -2:
        return ParsedMoney(None, currency, grouping, "more_than_two_fractional_digits", True)

    review = review or ambiguous_symbol or currency_review
    status = "valid_needs_review" if review else "valid"
    return ParsedMoney(amount, currency, grouping, status, review)


def select_monetary_candidate(
    candidates: list[dict[str, object]],
    *,
    expected_label: str,
    default_currency: str = "INR",
) -> CandidateSelection:
    """Select only a unique, explicitly label-matched value; never fuzzy-correct OCR.

    Each input candidate has ``label`` and ``raw_value`` keys. The raw text is
    consumed in memory and is not retained in the result. Repeated identical
    candidates remain review-required; differing candidates are inconclusive.
    """
    label_key = expected_label.strip().casefold()
    matched = [
        item for item in candidates
        if isinstance(item, dict)
        and isinstance(item.get("label"), str)
        and item["label"].strip().casefold() == label_key
    ]
    if not matched:
        return CandidateSelection(None, None, "missing_candidate", True, 0, 0)

    parsed = [parse_money(item.get("raw_value"), default_currency=default_currency) for item in matched]
    valid = [item for item in parsed if item.amount is not None]
    if not valid:
        return CandidateSelection(None, None, "no_valid_candidate", True, len(matched), 0)
    distinct = {(item.amount, item.currency) for item in valid}
    if len(distinct) > 1:
        return CandidateSelection(None, None, "conflicting_candidates", True, len(matched), len(valid))

    amount, currency = next(iter(distinct))
    if len(matched) > 1 or len(valid) != len(matched):
        return CandidateSelection(amount, currency, "duplicate_or_partially_invalid_candidates", True, len(matched), len(valid))
    selected = valid[0]
    return CandidateSelection(amount, currency, selected.status, selected.needs_human_review, len(matched), len(valid))
