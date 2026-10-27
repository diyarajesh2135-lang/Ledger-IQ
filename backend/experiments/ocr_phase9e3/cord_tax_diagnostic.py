"""Aggregate-only diagnosis of historical CORD tax-field misses.

This diagnostic reuses the frozen Phase 9E.1/9D arms. It is intended only to
explain the already-used CORD final split; it must not be used to tune settings
or presented as independent validation. Source text, IDs, paths, and monetary
values remain in memory and are never written to the report.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import json
from pathlib import Path
import re
import time
from typing import Any

from app.services.invoice_extraction_service import extract_invoice
from app.services.invoice_ocr_service import InvoiceOCRService
from app.services.invoice_preprocessing_service import preprocess_document
from experiments.ocr_phase9d.document import adaptive_preprocess_document
from experiments.ocr_phase9d.baseline import _legacy_field_map
from experiments.ocr_phase9d.field_extraction import extract_invoice_fields
from experiments.ocr_phase9e1.local_dataset import _inside, validate_local_dataset
from experiments.ocr_phase9e1.runner import (
    _ranker_field_map,
    _recognize_pages,
    _warm_recognizer,
    load_frozen_settings,
)


# CORD v2 labels are Indonesian Rupiah. This intentionally does not import the
# Indian-format parser and does not change the OCR/extractor inputs.
_RP_PREFIX = re.compile(r"^Rp\.?\s*", re.IGNORECASE)
_DOT_GROUPS = re.compile(r"^-?\d{1,3}(?:\.\d{3})+$")
_DOT_GROUPS_COMMA_DECIMAL = re.compile(r"^(-?\d{1,3}(?:\.\d{3})+),(\d{1,2})$")
_COMMA_DECIMAL = re.compile(r"^-?\d+,(\d{1,2})$")
_PLAIN_AMOUNT = re.compile(r"^-?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d{1,2})?$")
_OCR_NUMBER_TOKEN = re.compile(r"(?<![A-Za-z0-9])(?:Rp\.?\s*)?-?\d[\d.,]*(?![A-Za-z0-9])", re.IGNORECASE)
_TAX_FIELDS = ("total_tax", "cgst", "sgst", "igst")


def normalize_cord_amount(raw: str) -> Decimal | None:
    """Normalize only the converter's documented, unambiguous CORD IDR forms."""
    value = raw.strip()
    value = _RP_PREFIX.sub("", value, count=1).strip()
    if not value:
        return None
    if _DOT_GROUPS.fullmatch(value):
        value = value.replace(".", "")
    else:
        mixed = _DOT_GROUPS_COMMA_DECIMAL.fullmatch(value)
        if mixed:
            integer = mixed.group(1).replace(".", "")
            value = f"{integer}.{mixed.group(2)}"
        elif _COMMA_DECIMAL.fullmatch(value):
            integer, fraction = value.rsplit(",", 1)
            value = f"{integer}.{fraction}"
    if not _PLAIN_AMOUNT.fullmatch(value):
        return None
    try:
        number = Decimal(value.replace(",", ""))
        if not number.is_finite() or abs(number) > Decimal("1000000000000"):
            return None
        return number.quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return None


def _decimal_value(value: Any) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        number = Decimal(str(value).replace(",", ""))
        return number.quantize(Decimal("0.01")) if number.is_finite() else None
    except (InvalidOperation, ValueError):
        return None


def _ocr_contains_reference_amount(text: str, reference: Decimal) -> bool:
    """Clue only: a match anywhere in OCR text can be coincidental (e.g. a date)."""
    for match in _OCR_NUMBER_TOKEN.finditer(text):
        value = normalize_cord_amount(match.group(0))
        if value == reference:
            return True
    return False


def classify_tax_case(
    *,
    reference: Decimal,
    recognized_text: str,
    tax_prediction: Any,
    tax_candidates: list[dict[str, Any]],
    failed: bool = False,
) -> tuple[str, dict[str, bool]]:
    """Return one redacted diagnostic category and aggregate-only flags."""
    prediction = _decimal_value(tax_prediction)
    reference_in_text = _ocr_contains_reference_amount(recognized_text, reference)
    candidate_values = [_decimal_value(item.get("value")) for item in tax_candidates]
    exact_candidate = any(value == reference for value in candidate_values)
    flags = {
        "reference_amount_literal_match_in_ocr_text": reference_in_text,
        "tax_labeled_candidate_present": any(value is not None for value in candidate_values),
        "exact_tax_labeled_candidate_present": exact_candidate,
        "exact_tax_prediction": prediction == reference,
    }
    if failed:
        category = "processing_or_recognition_failure"
    elif prediction == reference:
        category = "exact_prediction_selected"
    elif exact_candidate:
        category = "exact_labeled_candidate_not_selected"
    elif reference_in_text and not flags["tax_labeled_candidate_present"]:
        category = "amount_visible_but_no_tax_labeled_candidate"
    elif reference_in_text:
        category = "amount_visible_but_tax_candidate_association_or_ranking_miss"
    elif flags["tax_labeled_candidate_present"]:
        category = "tax_labeled_candidate_present_but_reference_amount_not_visible"
    else:
        category = "reference_amount_not_visible_or_not_normalizable_in_ocr"
    return category, flags


def _extract_tax_candidates(extracted: dict[str, Any]) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    fields = extracted.get("fields", {})
    for name in _TAX_FIELDS:
        detail = fields.get(name, {})
        if isinstance(detail, dict):
            for item in detail.get("candidates", []):
                if isinstance(item, dict):
                    candidates.append(item)
    return candidates


def _field_value(fields: dict[str, Any], name: str) -> Any:
    detail = fields.get(name, {})
    return detail.get("value") if isinstance(detail, dict) else detail


def analyze_cord_tax_errors(validation: Any) -> dict[str, Any]:
    if not validation.valid:
        raise ValueError("cannot analyze an invalid local dataset")
    documents = [
        document for document in validation.documents
        if document.ground_truth_fields.get("total_tax") not in (None, "")
    ]
    if not documents:
        raise ValueError("selected split has no annotated tax values")
    origins = {document.origin for document in documents}
    if origins != {"real"}:
        raise ValueError("tax diagnostic requires real-origin documents only")

    config_payload, adaptive_config, field_config, config_hash = load_frozen_settings()
    service = InvoiceOCRService(lang=str(config_payload["recognizer_language"]))
    warmup = _warm_recognizer(service, adaptive_config)
    arm_counters: dict[str, Counter[str]] = {
        "baseline_production": Counter(),
        "adaptive_production_extractor": Counter(),
        "adaptive_field_ranker": Counter(),
    }
    flag_counters: dict[str, Counter[str]] = {key: Counter() for key in arm_counters}
    failure_types: Counter[str] = Counter()
    exact_review_counts = Counter()

    ordered_documents = sorted(documents, key=lambda item: item.document_id)
    for index, document in enumerate(ordered_documents, start=1):
        reference = _decimal_value(document.ground_truth_fields.get("total_tax"))
        if reference is None:
            failure_types["invalid_reference_value_unexpected"] += 1
            continue
        payload = document.path.read_bytes()
        extension = document.path.suffix.lower()
        baseline_text = ""
        adaptive_text = ""
        baseline_fields: dict[str, Any] = {}
        adaptive_fields: dict[str, Any] = {}
        ranker_fields: dict[str, Any] = {}
        ranker_candidates: list[dict[str, Any]] = []
        baseline_failed = False
        adaptive_failed = False
        ranker_failed = False

        try:
            baseline_pages = preprocess_document(payload, extension)
            baseline_results, baseline_page_text, baseline_errors = _recognize_pages(baseline_pages, service)
            baseline_text = "\n".join(baseline_page_text)
            baseline_failed = bool(baseline_errors)
            baseline_fields = _legacy_field_map(extract_invoice(baseline_results, document.document_id))
        except Exception as exc:
            baseline_failed = True
            failure_types[f"baseline:{type(exc).__name__}"] += 1

        try:
            adaptive_results = adaptive_preprocess_document(
                payload, extension, adaptive_config, int(config_payload["pdf_dpi"])
            )
            adaptive_pages = [result.processed_image for result in adaptive_results]
            adaptive_ocr_results, adaptive_page_text, adaptive_errors = _recognize_pages(adaptive_pages, service)
            adaptive_text = "\n".join(adaptive_page_text)
            adaptive_failed = bool(adaptive_errors) or not adaptive_results
            adaptive_fields = _legacy_field_map(extract_invoice(adaptive_ocr_results, document.document_id))
            extracted = extract_invoice_fields(adaptive_ocr_results, field_config)
            ranker_fields = _ranker_field_map(extracted)
            ranker_candidates = _extract_tax_candidates(extracted)
            ranker_failed = adaptive_failed
        except Exception as exc:
            adaptive_failed = True
            ranker_failed = True
            failure_types[f"adaptive:{type(exc).__name__}"] += 1

        cases = {
            "baseline_production": (baseline_text, _field_value(baseline_fields, "total_tax"), [], baseline_failed),
            "adaptive_production_extractor": (adaptive_text, _field_value(adaptive_fields, "total_tax"), [], adaptive_failed),
            "adaptive_field_ranker": (adaptive_text, _field_value(ranker_fields, "total_tax"), ranker_candidates, ranker_failed),
        }
        for arm, (text, prediction, candidates, failed) in cases.items():
            category, flags = classify_tax_case(
                reference=reference,
                recognized_text=text,
                tax_prediction=prediction,
                tax_candidates=candidates,
                failed=failed,
            )
            arm_counters[arm][category] += 1
            for flag, value in flags.items():
                flag_counters[arm][flag] += int(value)
            if arm == "adaptive_field_ranker" and flags["exact_tax_prediction"]:
                detail = ranker_fields.get("total_tax", {})
                exact_review_counts["exact_prediction_needs_human_review"] += int(
                    isinstance(detail, dict) and bool(detail.get("needs_human_review", True))
                )
                exact_review_counts["exact_prediction_not_flagged_review"] += int(
                    isinstance(detail, dict) and not bool(detail.get("needs_human_review", True))
                )
        print(json.dumps({
            "event": "tax_document_complete",
            "count": index,
            "total": len(ordered_documents),
            "failed_arms": [
                name for name, failed in (
                    ("baseline_production", baseline_failed),
                    ("adaptive_production_extractor", adaptive_failed),
                    ("adaptive_field_ranker", ranker_failed),
                ) if failed
            ],
        }), flush=True)

    n = len(documents)
    source_path = Path(__file__).resolve()
    return {
        "report_version": "phase9e3-cord-tax-diagnostic-v1",
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "data_kind": "public_annotated_real_indonesian_receipts_cord_v2",
        "dataset": {
            "id": "naver-clova-ix/cord-v2",
            "revision": "7f0115a4b758a71d6473b8d085751692da2fef98",
            "license": "CC BY 4.0",
            "source_split": "test",
            "project_split_label": "final",
        },
        "indian_document_evaluation": False,
        "selected_split": "final_historical_diagnostic_only",
        "labeled_tax_documents": n,
        "run_purpose": "diagnostic_only_not_tuning_or_confirmatory_validation",
        "recognizer": {
            "name": "existing InvoiceOCRService / PaddleOCR",
            "language": config_payload["recognizer_language"],
            "same_service_instance_all_documents_and_arms": True,
            "warmup_on_synthetic_fixture": warmup,
        },
        "frozen_config_sha256": config_hash,
        "diagnostic_script_sha256": hashlib.sha256(source_path.read_bytes()).hexdigest(),
        "arm_diagnostics": {
            arm: {
                "category_counts": dict(sorted(counter.items())),
                "aggregate_flags": dict(sorted(flag_counters[arm].items())),
                "failure_count_in_denominator": sum(
                    count for category, count in counter.items() if category == "processing_or_recognition_failure"
                ),
                "denominator": n,
            }
            for arm, counter in arm_counters.items()
        },
        "field_ranker_exact_review_counts": dict(exact_review_counts),
        "failure_types_by_exception_class": dict(sorted(failure_types.items())),
        "diagnostic_interpretation": [
            "The OCR-text amount check is a clue only: a matching number can occur coincidentally, for example in a date or identifier.",
            "A reference amount absent from recognized text does not distinguish OCR failure from reference alignment or numeric-format normalization failure.",
            "A visible amount without a labeled tax candidate indicates a label/parser-association coverage gap, not proof of a model or legal error.",
            "An exact labeled candidate not selected indicates candidate ranking/selection behavior; it is not a threshold-tuning recommendation because this is the historical final split.",
            "All counts are diagnostic summaries; no OCR text, document IDs, paths, reference values, or predictions are serialized.",
        ],
        "privacy": {
            "raw_documents_copied": False,
            "raw_documents_uploaded": False,
            "ocr_text_serialized": False,
            "reference_values_serialized": False,
            "predicted_values_serialized": False,
            "document_ids_or_paths_serialized": False,
        },
    }


def _render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# Phase 9E.3 — CORD tax extraction diagnostic",
        "",
        f"- **Data:** {report['data_kind']} (not Indian documents)",
        f"- **Split:** `{report['selected_split']}`",
        f"- **Documents with labeled tax:** {report['labeled_tax_documents']}",
        f"- **Purpose:** `{report['run_purpose']}`",
        f"- **Frozen config SHA-256:** `{report['frozen_config_sha256']}`",
        "- **Privacy:** No source text, IDs, paths, reference values, or predictions are in this report.",
        "",
        "## Aggregate diagnostics",
        "",
        "Categories are mutually exclusive per document and arm; all labeled documents remain in each denominator, including failures.",
        "",
        "| Arm | Diagnostic category | Documents |",
        "|---|---|---:|",
    ]
    for arm, summary in report["arm_diagnostics"].items():
        for category, count in summary["category_counts"].items():
            lines.append(f"| `{arm}` | `{category}` | {count} |")
        lines.append(f"| `{arm}` | **Denominator** | **{summary['denominator']}** |")
    lines.extend(["", "## Aggregate flags", "", "| Arm | Flag | Count |", "|---|---|---:|"])
    for arm, summary in report["arm_diagnostics"].items():
        for flag, count in summary["aggregate_flags"].items():
            lines.append(f"| `{arm}` | `{flag}` | {count} |")
    lines.extend([
        "",
        "## Interpretation limits",
        "",
        *[f"- {item}" for item in report["diagnostic_interpretation"]],
        "",
        "This analysis reruns the frozen pipeline only to diagnose historical CORD misses. It is exploratory, is not an independent test, and must not be used to select thresholds or claim Indian-document accuracy.",
        "",
    ])
    return "\n".join(lines)


def run_cli(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, required=True, help="Local external CORD converted-data root")
    parser.add_argument("--annotations", type=Path, required=True, help="Local external annotation CSV")
    parser.add_argument("--output", type=Path, required=True, help="External directory for aggregate-only outputs")
    args = parser.parse_args(argv)
    project_root = Path(__file__).resolve().parents[3]
    data_root = args.data_root.expanduser().resolve(strict=False)
    annotations = args.annotations.expanduser().resolve(strict=False)
    output = args.output.expanduser().resolve(strict=False)
    if _inside(data_root, project_root) or _inside(annotations, project_root) or _inside(output, project_root):
        parser.error("data, annotations, and results must remain outside the project/checkpoint tree")
    if _inside(output, data_root):
        parser.error("aggregate results must be separate from the raw data directory")
    validation = validate_local_dataset(data_root, annotations, split="final")
    if not validation.valid:
        print(json.dumps({"status": "invalid_dataset", "error_count": len(validation.errors)}, indent=2))
        return 2
    report = analyze_cord_tax_errors(validation)
    markdown = _render_markdown(report)
    output.mkdir(parents=True, exist_ok=True)
    (output / "cord_tax_diagnostic.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    (output / "cord_tax_diagnostic.md").write_text(markdown + "\n", encoding="utf-8")
    print(json.dumps({
        "status": "completed",
        "labeled_tax_documents": report["labeled_tax_documents"],
        "outputs": ["cord_tax_diagnostic.json", "cord_tax_diagnostic.md"],
        "privacy": report["privacy"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(run_cli())
