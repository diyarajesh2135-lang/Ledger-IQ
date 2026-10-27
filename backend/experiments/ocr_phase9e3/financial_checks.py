"""Evidence-conscious arithmetic checks for isolated Phase 9E.3 experiments.

These checks establish arithmetic consistency only; they do not calculate
statutory tax, interpret applicability, or establish legal compliance.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Mapping


TAX_COMPONENTS = ("cgst", "sgst", "utgst", "igst", "cess")
_OPTIONAL_ADJUSTMENTS = ("discount_amount", "other_charges", "round_off")


@dataclass(frozen=True)
class ArithmeticCheck:
    status: str
    expected_amount: Decimal | None
    observed_amount: Decimal | None
    difference: Decimal | None
    missing_inputs: tuple[str, ...]
    explanation: str


def sum_tax_components(
    components: Mapping[str, Decimal | None],
    *,
    confirmed_zero: frozenset[str] = frozenset(),
) -> ArithmeticCheck:
    """Sum explicit tax components; missing values are not assumed to be zero."""
    unknown_names = set(components) - set(TAX_COMPONENTS)
    unknown_zero_names = set(confirmed_zero) - set(TAX_COMPONENTS)
    if unknown_names or unknown_zero_names:
        raise ValueError("unsupported tax component name")
    missing = tuple(sorted(name for name in TAX_COMPONENTS if components.get(name) is None and name not in confirmed_zero))
    if missing:
        return ArithmeticCheck(
            "inconclusive", None, None, None, missing,
            "At least one tax component is unavailable and was not explicitly confirmed absent/zero.",
        )
    values = [components[name] for name in TAX_COMPONENTS if components.get(name) is not None]
    if any(not value.is_finite() for value in values):
        return ArithmeticCheck("inconclusive", None, None, None, (), "A tax component is not finite.")
    total = sum(values, Decimal("0"))
    return ArithmeticCheck("component_sum_available", total, None, None, (), "Arithmetic sum only; no tax treatment or legal conclusion is inferred.")


def reconcile_invoice_amounts(
    *,
    subtotal: Decimal | None,
    total_tax: Decimal | None,
    total_amount: Decimal | None,
    subtotal_basis: str,
    discount_amount: Decimal | None = None,
    other_charges: Decimal | None = None,
    round_off: Decimal | None = None,
    confirmed_zero: frozenset[str] = frozenset(),
    tolerance: Decimal,
) -> ArithmeticCheck:
    """Check a stated equation with explicit adjustment and rounding assumptions.

    Equation: (subtotal - discount, if subtotal is before discount; otherwise
    subtotal) + total tax + other charges + round-off = invoice total.
    Unavailable optional values need explicit membership in ``confirmed_zero``.
    A tolerance is mandatory and caller-selected; it is never silently inferred.
    """
    if tolerance < 0 or not tolerance.is_finite():
        raise ValueError("tolerance must be finite and non-negative")
    invalid_zero = set(confirmed_zero) - set(_OPTIONAL_ADJUSTMENTS)
    if invalid_zero:
        raise ValueError("confirmed_zero contains an unsupported adjustment")
    if subtotal_basis not in {"before_discount", "after_discount"}:
        return ArithmeticCheck(
            "inconclusive", None, total_amount, None, ("subtotal_basis",),
            "It is unknown whether the subtotal already includes the discount.",
        )

    missing = [
        name for name, value in (("subtotal", subtotal), ("total_tax", total_tax), ("total_amount", total_amount))
        if value is None
    ]
    values = {
        "subtotal": subtotal,
        "total_tax": total_tax,
        "total_amount": total_amount,
        "discount_amount": discount_amount,
        "other_charges": other_charges,
        "round_off": round_off,
    }
    for name in _OPTIONAL_ADJUSTMENTS:
        if values[name] is None and name not in confirmed_zero:
            missing.append(name)
    missing = sorted(set(missing))
    if missing:
        return ArithmeticCheck(
            "inconclusive", None, total_amount, None, tuple(missing),
            "Required amounts or explicit zero/absence confirmations are missing.",
        )
    if any(value is not None and not value.is_finite() for value in values.values()):
        return ArithmeticCheck("inconclusive", None, total_amount, None, (), "An amount is not finite.")

    assert subtotal is not None and total_tax is not None and total_amount is not None
    discount = discount_amount if discount_amount is not None else Decimal("0")
    charges = other_charges if other_charges is not None else Decimal("0")
    rounding = round_off if round_off is not None else Decimal("0")
    after_discount = subtotal - discount if subtotal_basis == "before_discount" else subtotal
    expected = after_discount + total_tax + charges + rounding
    difference = total_amount - expected
    status = "arithmetically_consistent" if abs(difference) <= tolerance else "arithmetically_inconsistent"
    return ArithmeticCheck(
        status, expected, total_amount, difference, (),
        "Arithmetic comparison only; this does not establish tax correctness or statutory compliance.",
    )
