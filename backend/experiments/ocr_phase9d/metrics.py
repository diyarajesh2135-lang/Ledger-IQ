"""Metrics for OCR and invoice-field experiments; no implicit imputation of labels."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal, InvalidOperation
import re
import unicodedata
from typing import Any


def _normal_text(value: Any) -> str:
    text = unicodedata.normalize("NFKC", "" if value is None else str(value))
    return " ".join(text.casefold().split())


def edit_distance(reference: str, hypothesis: str) -> int:
    """Levenshtein distance with O(min(n,m)) working memory."""
    if len(reference) < len(hypothesis):
        reference, hypothesis = hypothesis, reference
    previous = list(range(len(hypothesis) + 1))
    for i, ref_char in enumerate(reference, start=1):
        current = [i]
        for j, hyp_char in enumerate(hypothesis, start=1):
            current.append(min(
                current[-1] + 1,
                previous[j] + 1,
                previous[j - 1] + (ref_char != hyp_char),
            ))
        previous = current
    return previous[-1]


def character_error_counts(reference: str, hypothesis: str) -> tuple[int, int]:
    ref, hyp = _normal_text(reference), _normal_text(hypothesis)
    return edit_distance(ref, hyp), max(1, len(ref))


def _token_edit_distance(reference: list[str], hypothesis: list[str]) -> int:
    if len(reference) < len(hypothesis):
        reference, hypothesis = hypothesis, reference
    previous = list(range(len(hypothesis) + 1))
    for i, ref_token in enumerate(reference, start=1):
        current = [i]
        for j, hyp_token in enumerate(hypothesis, start=1):
            current.append(min(current[-1] + 1, previous[j] + 1, previous[j - 1] + (ref_token != hyp_token)))
        previous = current
    return previous[-1]


def word_error_counts(reference: str, hypothesis: str) -> tuple[int, int]:
    ref = _normal_text(reference).split()
    hyp = _normal_text(hypothesis).split()
    return _token_edit_distance(ref, hyp), max(1, len(ref))


def _canonical(field: str, value: Any) -> str | None:
    if value is None or value == "":
        return None
    if field in {"subtotal", "cgst", "sgst", "igst", "total_tax", "total_amount"}:
        try:
            amount = Decimal(re.sub(r"[^0-9.\-]", "", str(value).replace(",", "")))
            if not amount.is_finite():
                return None
            return f"{amount.quantize(Decimal('0.01')):.2f}"
        except (InvalidOperation, ValueError):
            return None
    if field == "invoice_date":
        text = str(value).strip()
        for fmt in (
            "%Y-%m-%d", "%Y/%m/%d", "%d/%m/%Y", "%d-%m-%Y",
            "%d/%m/%y", "%d-%m-%y", "%d %b %Y", "%d %B %Y",
        ):
            try:
                return datetime.strptime(text, fmt).date().isoformat()
            except ValueError:
                continue
        return _normal_text(text)
    if field == "invoice_number":
        return re.sub(r"\s+", "", _normal_text(value))
    return _normal_text(value).strip(" .,:;-")


def evaluate_arm(records: list[dict[str, Any]], fields: list[str] | None = None) -> dict[str, Any]:
    """Aggregate per-arm recognition, field, arithmetic, latency and failure outcomes."""
    fields = fields or ["vendor", "invoice_number", "invoice_date", "subtotal", "cgst", "sgst", "igst", "total_tax", "total_amount", "currency"]
    cer_edits = cer_chars = wer_edits = wer_words = 0
    n_cer = n_wer = 0
    latency = []
    failures = 0
    field_stats = {name: {"documents_scored": 0, "candidate_present": 0, "candidate_exact": 0, "accepted_exact": 0, "needs_review": 0} for name in fields}
    arithmetic_total = arithmetic_pass = 0
    for record in records:
        arm = record.get("arm", {})
        if arm.get("failed"):
            failures += 1
        if arm.get("latency_ms") is not None:
            latency.append(float(arm["latency_ms"]))
        hyp_text = arm.get("recognized_text")
        ref_text = record.get("ground_truth_text")
        if hyp_text is not None and ref_text is not None:
            edits, chars = character_error_counts(ref_text, hyp_text)
            cer_edits += edits; cer_chars += chars; n_cer += 1
            edits, words = word_error_counts(ref_text, hyp_text)
            wer_edits += edits; wer_words += words; n_wer += 1
        predicted = arm.get("fields", {})
        truth = record.get("ground_truth_fields", {})
        for name in fields:
            if name not in truth or truth[name] is None or truth[name] == "":
                continue
            stat = field_stats[name]
            stat["documents_scored"] += 1
            outcome = predicted.get(name, {})
            if not isinstance(outcome, dict):
                outcome = {"value": outcome}
            value = outcome.get("value")
            review = bool(outcome.get("needs_human_review", outcome.get("needs_review", value is None)))
            if value is not None and value != "":
                stat["candidate_present"] += 1
            equal = _canonical(name, value) == _canonical(name, truth[name]) and value is not None
            if equal:
                stat["candidate_exact"] += 1
                if not review:
                    stat["accepted_exact"] += 1
            if review:
                stat["needs_review"] += 1
        arithmetic = arm.get("arithmetic_validation")
        if isinstance(arithmetic, dict) and arithmetic.get("checked"):
            arithmetic_total += 1
            arithmetic_pass += int(bool(arithmetic.get("passes")))

    per_field = {}
    total_scored = total_present = total_exact = total_accepted_exact = total_review = 0
    for name, stats in field_stats.items():
        n = stats["documents_scored"]
        per_field[name] = {
            **stats,
            "candidate_coverage": stats["candidate_present"] / n if n else None,
            "candidate_exact_match_accuracy": stats["candidate_exact"] / n if n else None,
            "accepted_exact_match_accuracy": stats["accepted_exact"] / max(1, n - stats["needs_review"]) if n > stats["needs_review"] else None,
            "review_rate": stats["needs_review"] / n if n else None,
        }
        total_scored += n; total_present += stats["candidate_present"]
        total_exact += stats["candidate_exact"]; total_accepted_exact += stats["accepted_exact"]
        total_review += stats["needs_review"]
    n_fields = total_scored
    return {
        "documents_evaluated": len(records),
        "documents_with_recognition_text": n_cer,
        "character_error_rate_micro": cer_edits / cer_chars if n_cer else None,
        "word_error_rate_micro": wer_edits / wer_words if n_wer else None,
        "field_comparisons": n_fields,
        "field_candidate_coverage_micro": total_present / n_fields if n_fields else None,
        "field_candidate_exact_match_micro": total_exact / n_fields if n_fields else None,
        "field_accepted_exact_match_micro": total_accepted_exact / max(1, n_fields - total_review) if n_fields > total_review else None,
        "field_review_rate_micro": total_review / n_fields if n_fields else None,
        "per_field": per_field,
        "financial_arithmetic_checks": arithmetic_total,
        "financial_arithmetic_validation_rate": arithmetic_pass / arithmetic_total if arithmetic_total else None,
        "failures": failures,
        "failure_rate": failures / len(records) if records else None,
        "mean_latency_ms": sum(latency) / len(latency) if latency else None,
        "p95_latency_ms": float(sorted(latency)[min(len(latency) - 1, int(.95 * len(latency)))]) if latency else None,
        "latency_observations": len(latency),
        "metric_notes": [
            "Text edit rates use Unicode NFKC, case-folded, whitespace-normalized OCR strings; punctuation and decimal points remain significant.",
            "Field exact-match uses field-specific canonicalization; candidate accuracy includes values flagged for review, accepted accuracy excludes review-marked candidates.",
            "A missing ground-truth field is not scored; report denominators per field.",
            "Arithmetic validation rate is computed only when all required amount candidates exist and is not proof of invoice correctness.",
        ],
    }
