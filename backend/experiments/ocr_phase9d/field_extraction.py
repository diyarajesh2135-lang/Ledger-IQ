"""Explainable candidate ranking for financial fields; not a production schema."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
import re
from typing import Any, Iterable

import numpy as np

from app.models.invoice_schemas import OCRResult


@dataclass(frozen=True)
class FieldExtractionConfig:
    minimum_candidate_score: float = 0.60
    minimum_winner_margin: float = 0.08
    minimum_ocr_confidence: float = 0.35
    arithmetic_tolerance: float = 0.02
    total_relative_tolerance: float = 0.00001


@dataclass
class OCRLine:
    text: str
    confidence: float
    page_number: int
    center_y: float | None
    height: float | None


# Contributions sum to at most 1.00. Scores rank candidates; they are not
# calibrated probabilities. Vendor uses visible text quality and top position
# because a literal vendor keyword is often absent.
_WEIGHTS = {
    "vendor": {"ocr_confidence": .30, "keyword": .00, "format": .40, "proximity": .30, "arithmetic": .00},
    "invoice_number": {"ocr_confidence": .30, "keyword": .32, "format": .25, "proximity": .13, "arithmetic": .00},
    "invoice_date": {"ocr_confidence": .28, "keyword": .30, "format": .28, "proximity": .14, "arithmetic": .00},
    "subtotal": {"ocr_confidence": .28, "keyword": .34, "format": .24, "proximity": .14, "arithmetic": .00},
    "cgst": {"ocr_confidence": .28, "keyword": .34, "format": .24, "proximity": .14, "arithmetic": .00},
    "sgst": {"ocr_confidence": .28, "keyword": .34, "format": .24, "proximity": .14, "arithmetic": .00},
    "igst": {"ocr_confidence": .28, "keyword": .34, "format": .24, "proximity": .14, "arithmetic": .00},
    "total_tax": {"ocr_confidence": .28, "keyword": .34, "format": .24, "proximity": .14, "arithmetic": .00},
    "total_amount": {"ocr_confidence": .27, "keyword": .30, "format": .20, "proximity": .13, "arithmetic": .10},
    "currency": {"ocr_confidence": .28, "keyword": .35, "format": .27, "proximity": .10, "arithmetic": .00},
}

_LABELS = {
    "invoice_number": re.compile(r"\b(?:invoice|inv\.?|bill)\s*(?:number|no\.?|#)?\s*[:#\-]?", re.I),
    "invoice_date": re.compile(r"\b(?:invoice\s*)?date\s*[:#\-]?", re.I),
    "subtotal": re.compile(r"\b(?:sub\s*total|subtotal|taxable\s+(?:value|amount))\s*[:#\-]?", re.I),
    "cgst": re.compile(r"\bCGST\s*[:#\-]?", re.I),
    "sgst": re.compile(r"\bSGST\s*[:#\-]?", re.I),
    "igst": re.compile(r"\bIGST\s*[:#\-]?", re.I),
    "total_tax": re.compile(r"\b(?:total\s+tax|tax\s+amount|GST\s+total)\s*[:#\-]?", re.I),
    "total_amount": re.compile(r"\b(?:grand\s+total|invoice\s+total|total\s+amount|net\s+payable|amount\s+due|balance\s+due|total)\s*[:#\-]?", re.I),
}
_DATE_PATTERN = re.compile(
    r"(?<!\w)(?:\d{4}[./-]\d{1,2}[./-]\d{1,2}|\d{1,2}[./-]\d{1,2}[./-]\d{2,4}|\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4}|[A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4})(?!\w)"
)
_MONEY_PATTERN = re.compile(
    r"(?<![A-Za-z0-9])(?:₹|\$|€|£|INR\b|USD\b|EUR\b|GBP\b|Rs\.?\b)?\s*(-?\d[\d,]*(?:\.\d{1,2})?)(?!\w)",
    re.I,
)
_CURRENCY_PATTERNS = [
    (re.compile(r"\bINR\b|₹|\bRs\.?\b", re.I), "INR", False),
    (re.compile(r"\bUSD\b|\bUS\$", re.I), "USD", False),
    (re.compile(r"\bEUR\b|€", re.I), "EUR", False),
    (re.compile(r"\bGBP\b|£", re.I), "GBP", False),
    (re.compile(r"\$"), "USD", True),
]


def _box_metrics(box: Any) -> tuple[float | None, float | None, float | None]:
    if box is None:
        return None, None, None
    try:
        points = np.asarray(box, dtype=float).reshape(-1, 2)
        if points.shape[0] < 2 or not np.isfinite(points).all():
            return None, None, None
        return float(np.mean(points[:, 1])), float(np.max(points[:, 1]) - np.min(points[:, 1])), float(np.min(points[:, 0]))
    except (TypeError, ValueError):
        return None, None, None


def _lines_from_results(results: Iterable[OCRResult]) -> list[OCRLine]:
    output: list[OCRLine] = []
    for result in results:
        positioned = []
        for token in result.tokens:
            center, height, left = _box_metrics(token.bounding_box)
            positioned.append((center, height, left, token))
        if not positioned:
            for index, text in enumerate((line.strip() for line in result.text.splitlines()) , start=1):
                if text:
                    output.append(OCRLine(text, .45, result.page_number, float(index), 1.0))
            continue
        positioned.sort(key=lambda item: (item[0] if item[0] is not None else float("inf"), item[2] if item[2] is not None else float("inf")))
        groups: list[list[tuple]] = []
        for item in positioned:
            center, height, _, token = item
            if center is None:
                groups.append([item])
                continue
            if not groups:
                groups.append([item])
                continue
            last_center = np.mean([row[0] for row in groups[-1] if row[0] is not None]) if any(row[0] is not None for row in groups[-1]) else None
            last_height = np.mean([row[1] for row in groups[-1] if row[1] is not None]) if any(row[1] is not None for row in groups[-1]) else None
            tolerance = max(8.0, .55 * max(height or 0.0, last_height or 0.0))
            if last_center is not None and abs(center - last_center) <= tolerance:
                groups[-1].append(item)
            else:
                groups.append([item])
        for group in groups:
            group.sort(key=lambda item: item[2] if item[2] is not None else 0.0)
            text = " ".join(str(item[3].text).strip() for item in group if str(item[3].text).strip())
            if not text:
                continue
            centers = [item[0] for item in group if item[0] is not None]
            heights = [item[1] for item in group if item[1] is not None]
            output.append(OCRLine(
                text=text,
                confidence=float(np.mean([float(item[3].confidence) for item in group])),
                page_number=result.page_number,
                center_y=float(np.mean(centers)) if centers else None,
                height=float(np.mean(heights)) if heights else None,
            ))
    return output


def _parse_date(raw: str) -> tuple[str | None, bool]:
    text = raw.strip().replace(".", "/")
    formats = (
        "%Y/%m/%d", "%Y-%m-%d", "%Y/%d/%m",
        "%d/%m/%Y", "%m/%d/%Y", "%d-%m-%Y", "%m-%d-%Y",
        "%d/%m/%y", "%m/%d/%y", "%d-%m-%y", "%m-%d-%y",
        "%d %B %Y", "%d %b %Y", "%B %d %Y", "%b %d %Y",
    )
    dates = set()
    for fmt in formats:
        try:
            dates.add(datetime.strptime(text.replace(",", ""), fmt).date().isoformat())
        except ValueError:
            pass
    if not dates:
        return None, False
    return sorted(dates)[0], len(dates) > 1


def _parse_money(raw: str) -> tuple[str | None, bool]:
    cleaned = raw.strip().replace(",", "")
    match = re.search(r"-?\d+(?:\.\d{1,2})?", cleaned)
    if not match:
        return None, False
    try:
        amount = Decimal(match.group(0))
        if not amount.is_finite() or abs(amount) > Decimal("1000000000000"):
            return None, False
        return f"{amount.quantize(Decimal('0.01')):.2f}", amount >= 0
    except InvalidOperation:
        return None, False


def _score(
    field: str,
    value: Any,
    raw_text: str,
    confidence: float,
    keyword: float,
    format_valid: float,
    proximity: float,
    arithmetic: float = 0.0,
    ambiguous: bool = False,
) -> dict[str, Any]:
    weights = _WEIGHTS[field]
    components = {
        "ocr_confidence": round(weights["ocr_confidence"] * max(0.0, min(1.0, confidence)), 4),
        "keyword_match": round(weights["keyword"] * max(0.0, min(1.0, keyword)), 4),
        "format_validity": round(weights["format"] * max(0.0, min(1.0, format_valid)), 4),
        "spatial_proximity": round(weights["proximity"] * max(0.0, min(1.0, proximity)), 4),
        "arithmetic_support": round(weights["arithmetic"] * max(0.0, min(1.0, arithmetic)), 4),
    }
    score = round(sum(components.values()), 4)
    return {
        "field": field,
        "value": value,
        "raw_text": raw_text,
        "score": score,
        "score_is_calibrated_probability": False,
        "ocr_confidence_raw": max(0.0, min(1.0, confidence)),
        "feature_contributions": components,
        "ambiguous": bool(ambiguous),
    }


def _field_context(lines: list[OCRLine], index: int) -> float:
    if index < 0 or index >= len(lines):
        return 0.0
    # Same-line label/value is strongest; a directly adjacent line is weaker.
    return 1.0 if index >= 0 else 0.0


def _candidates_for_label(lines: list[OCRLine], field: str) -> list[dict[str, Any]]:
    label = _LABELS[field]
    candidates = []
    for index, line in enumerate(lines):
        match = label.search(line.text)
        if not match:
            continue
        tail = line.text[match.end():]
        value_line = line
        proximity = 1.0
        if field == "invoice_number":
            found = re.search(r"\b([A-Z0-9][A-Z0-9\-/]{1,})\b", tail, re.I)
            value = found.group(1).upper() if found else None
            valid = bool(found and re.search(r"[A-Z]", value) and re.search(r"\d", value))
        elif field == "invoice_date":
            date_match = _DATE_PATTERN.search(tail)
            if not date_match and index + 1 < len(lines):
                date_match = _DATE_PATTERN.search(lines[index + 1].text)
                if date_match:
                    value_line = lines[index + 1]
                    proximity = .68
            value, ambiguous = _parse_date(date_match.group(0)) if date_match else (None, False)
            valid = value is not None
        else:
            money_match = _MONEY_PATTERN.search(tail)
            if not money_match and index + 1 < len(lines):
                money_match = _MONEY_PATTERN.search(lines[index + 1].text)
                if money_match:
                    value_line = lines[index + 1]
                    proximity = .68
            value, valid = _parse_money(money_match.group(0)) if money_match else (None, False)
            ambiguous = False
        if value is None:
            continue
        candidate = _score(field, value, value_line.text, value_line.confidence, 1.0, float(valid), proximity, ambiguous=ambiguous if field == "invoice_date" else False)
        candidate["source_line_index"] = index
        candidates.append(candidate)
    return candidates


def _vendor_candidates(lines: list[OCRLine]) -> list[dict[str, Any]]:
    candidates = []
    exclusion = re.compile(r"\b(invoice|inv\.?|bill|date|subtotal|tax|cgst|sgst|igst|total|amount|gstin|phone|mobile|email|address)\b", re.I)
    for index, line in enumerate(lines[:8]):
        text = re.sub(r"\s+", " ", line.text).strip(" :-")
        letters = sum(ch.isalpha() for ch in text)
        if len(text) < 3 or letters < 2 or exclusion.search(text) or _DATE_PATTERN.search(text) or _MONEY_PATTERN.search(text):
            continue
        format_valid = min(1.0, letters / max(len(text), 1) * 1.5)
        # Top-of-page company names are common, but this is a weak layout prior.
        proximity = max(.2, 1.0 - .11 * index)
        candidate = _score("vendor", text, line.text, line.confidence, 0.0, format_valid, proximity)
        candidate["source_line_index"] = index
        candidates.append(candidate)
    return candidates


def _currency_candidates(lines: list[OCRLine]) -> list[dict[str, Any]]:
    candidates = []
    for index, line in enumerate(lines):
        for pattern, value, ambiguous in _CURRENCY_PATTERNS:
            if pattern.search(line.text):
                candidate = _score(
                    "currency", value, line.text, line.confidence, 1.0,
                    .72 if ambiguous else 1.0, 1.0 if index < len(lines) else .5,
                    ambiguous=ambiguous,
                )
                candidate["source_line_index"] = index
                candidates.append(candidate)
    return candidates


def _finalize(candidates: list[dict[str, Any]], config: FieldExtractionConfig) -> dict[str, Any]:
    # Repeated identical OCR evidence is corroboration, not a competing value.
    # Keep its strongest explanation and count the repeated observations.
    unique: dict[str, dict[str, Any]] = {}
    for candidate in candidates:
        key = str(candidate["value"]).casefold()
        if key not in unique:
            unique[key] = {**candidate, "evidence_count": 1}
        else:
            previous = unique[key]
            evidence_count = previous["evidence_count"] + 1
            if candidate["score"] > previous["score"]:
                unique[key] = {**candidate, "evidence_count": evidence_count}
            else:
                previous["evidence_count"] = evidence_count
    candidates = list(unique.values())
    candidates.sort(key=lambda item: (-item["score"], item.get("source_line_index", 10**9), str(item["value"])))
    if not candidates:
        return {"value": None, "score": 0.0, "status": "MISSING_REVIEW", "needs_human_review": True, "reason": "no_candidate", "candidates": []}
    winner = candidates[0]
    second = candidates[1]["score"] if len(candidates) > 1 else 0.0
    margin = winner["score"] - second
    review_reasons = []
    if winner["score"] < config.minimum_candidate_score:
        review_reasons.append("score_below_configured_threshold")
    if winner.get("ocr_confidence_raw", 1.0) < config.minimum_ocr_confidence:
        review_reasons.append("ocr_confidence_below_configured_threshold")
    if len(candidates) > 1 and margin < config.minimum_winner_margin:
        review_reasons.append("ambiguous_candidate_margin")
    if winner.get("ambiguous"):
        review_reasons.append("ambiguous_value_format")
    needs_review = bool(review_reasons)
    return {
        "value": winner["value"],
        "score": winner["score"],
        "score_is_calibrated_probability": False,
        "status": "NEEDS_HUMAN_REVIEW" if needs_review else "RANKED_CANDIDATE",
        "needs_human_review": needs_review,
        "review_reasons": review_reasons,
        "winner_margin": round(margin, 4),
        "feature_contributions": winner["feature_contributions"],
        "raw_text": winner["raw_text"],
        "candidates": candidates[:5],
    }


def extract_invoice_fields(
    ocr_results: Iterable[OCRResult],
    config: FieldExtractionConfig | None = None,
) -> dict[str, Any]:
    """Rank invoice field candidates and explicitly flag missing/ambiguous values."""
    config = config or FieldExtractionConfig()
    results = list(ocr_results)
    lines = _lines_from_results(results)
    flat_text = "\n".join(line.text for line in lines)
    by_field: dict[str, list[dict[str, Any]]] = {field: [] for field in _WEIGHTS}
    by_field["vendor"] = _vendor_candidates(lines)
    for field in ("invoice_number", "invoice_date", "subtotal", "cgst", "sgst", "igst", "total_tax", "total_amount"):
        by_field[field] = _candidates_for_label(lines, field)
    by_field["currency"] = _currency_candidates(lines)

    # Arithmetic is a supporting feature only. It can modestly rank total
    # candidates, but never overrides a missing/ambiguous field or proves truth.
    def first_amount(name: str) -> Decimal | None:
        if not by_field[name]:
            return None
        try:
            return Decimal(str(sorted(by_field[name], key=lambda item: -item["score"])[0]["value"]))
        except InvalidOperation:
            return None
    subtotal = first_amount("subtotal")
    tax_values = [first_amount(name) for name in ("cgst", "sgst", "igst")]
    total_tax = first_amount("total_tax")
    total = first_amount("total_amount")
    tax_sum = sum((value for value in tax_values if value is not None), Decimal("0"))
    has_component_tax = any(value is not None for value in tax_values)
    tax = tax_sum if has_component_tax else total_tax
    arithmetic = None
    if subtotal is not None and tax is not None and total is not None:
        difference = abs(subtotal + tax - total)
        allowed = max(Decimal(str(config.arithmetic_tolerance)), abs(total) * Decimal(str(config.total_relative_tolerance)))
        arithmetic = {"checked": True, "passes": difference <= allowed, "difference": f"{difference:.2f}", "tolerance": f"{allowed:.2f}", "support_only": True}
        support = 1.0 if difference <= allowed else 0.0
        for candidate in by_field["total_amount"]:
            field = "total_amount"
            weights = _WEIGHTS[field]
            prior = candidate["feature_contributions"]["arithmetic_support"]
            candidate["feature_contributions"]["arithmetic_support"] = round(weights["arithmetic"] * support, 4)
            candidate["score"] = round(candidate["score"] - prior + candidate["feature_contributions"]["arithmetic_support"], 4)
    else:
        arithmetic = {"checked": False, "passes": None, "reason": "subtotal, tax, or total not available", "support_only": True}

    fields = {name: _finalize(candidates, config) for name, candidates in by_field.items()}
    return {
        "fields": fields,
        "arithmetic_validation": arithmetic,
        "raw_text": flat_text,
        "scoring_method": {
            "ranking_features": ["OCR token confidence", "field keyword/label match", "format validity", "same/adjacent-line spatial proximity", "arithmetic consistency support for total only"],
            "weighted_contributions": _WEIGHTS,
            "score_interpretation": "transparent candidate ranking score in [0,1], not a calibrated probability or a correctness guarantee",
            "low_score_or_close_candidates": "marked NEEDS_HUMAN_REVIEW according to configurable thresholds",
            "arithmetic_role": "supporting evidence only; never proof or sole acceptance criterion",
        },
        "config": {
            "minimum_candidate_score": config.minimum_candidate_score,
            "minimum_winner_margin": config.minimum_winner_margin,
            "minimum_ocr_confidence": config.minimum_ocr_confidence,
            "arithmetic_tolerance": config.arithmetic_tolerance,
            "total_relative_tolerance": config.total_relative_tolerance,
        },
    }
