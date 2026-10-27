"""Paired, local-only real-document evaluation built on Phase 9D components.

This module never serializes source images, file paths, IDs, OCR text, annotation
text, or predicted field values. It returns metrics and pseudonymous per-document
comparisons only.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import asdict
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import importlib.metadata
import json
import platform
import resource
from pathlib import Path
import shutil
import time
from typing import Any
import zlib

import cv2
import numpy as np

from app.models.invoice_schemas import OCRResult
from app.services.invoice_extraction_service import extract_invoice
from app.services.invoice_ocr_service import InvoiceOCRService
from app.services.invoice_preprocessing_service import preprocess_document
from experiments.ocr_phase9d.adaptive import AdaptiveConfig, adaptive_preprocess_image
from experiments.ocr_phase9d.baseline import _legacy_field_map
from experiments.ocr_phase9d.dataset import existing_project_fixture_sample
from experiments.ocr_phase9d.document import adaptive_preprocess_document
from experiments.ocr_phase9d.field_extraction import FieldExtractionConfig, extract_invoice_fields
from experiments.ocr_phase9d.metrics import (
    _canonical,
    character_error_counts,
    evaluate_arm,
    word_error_counts,
)
from experiments.ocr_phase9d.quality import QualityThresholds, analyze_image_quality
from experiments.ocr_phase9e1.local_dataset import DatasetValidation, LocalDocument


PACKAGE_DIR = Path(__file__).resolve().parent
FROZEN_CONFIG_PATH = PACKAGE_DIR / "frozen_config.json"
TARGET_FIELDS = ("invoice_number", "invoice_date", "subtotal", "total_tax", "total_amount")
ARM_BASELINE = "baseline_production_preprocess_plus_production_extractor"
ARM_ADAPTIVE = "adaptive_preprocess_plus_production_extractor"
ARM_RANKER = "adaptive_preprocess_plus_experimental_field_ranker"
ARM_NAMES = (ARM_BASELINE, ARM_ADAPTIVE, ARM_RANKER)
MIN_SUBGROUP_N = 5
BOOTSTRAP_REPLICATES = 4000


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _source_hashes() -> dict[str, str]:
    project = Path(__file__).resolve().parents[3]
    paths = (
        PACKAGE_DIR / "frozen_config.json",
        PACKAGE_DIR / "local_dataset.py",
        PACKAGE_DIR / "runner.py",
        PACKAGE_DIR / "run_benchmark.py",
        project / "backend/experiments/ocr_phase9d/adaptive.py",
        project / "backend/experiments/ocr_phase9d/baseline.py",
        project / "backend/experiments/ocr_phase9d/document.py",
        project / "backend/experiments/ocr_phase9d/field_extraction.py",
        project / "backend/experiments/ocr_phase9d/metrics.py",
        project / "backend/experiments/ocr_phase9d/quality.py",
        project / "backend/app/services/invoice_ocr_service.py",
        project / "backend/app/services/invoice_preprocessing_service.py",
        project / "backend/app/services/invoice_extraction_service.py",
    )
    return {path.relative_to(project).as_posix(): _sha256_file(path) for path in paths}


def load_frozen_settings() -> tuple[dict[str, Any], AdaptiveConfig, FieldExtractionConfig, str]:
    config_bytes = FROZEN_CONFIG_PATH.read_bytes()
    payload = json.loads(config_bytes.decode("utf-8"))
    quality = QualityThresholds(**payload["quality_thresholds"])
    adaptive = AdaptiveConfig(quality=quality, **payload["adaptive_preprocessing"])
    fields = FieldExtractionConfig(**payload["field_extraction"])
    return payload, adaptive, fields, hashlib.sha256(config_bytes).hexdigest()


def _empty_field_map() -> dict[str, dict[str, Any]]:
    return {name: {"value": None, "needs_human_review": True} for name in TARGET_FIELDS}


def _recognize_pages(
    pages: list[np.ndarray], service: Any,
) -> tuple[list[OCRResult], list[str], list[dict[str, Any]]]:
    results: list[OCRResult] = []
    page_text: list[str] = []
    failures: list[dict[str, Any]] = []
    for page_number, page in enumerate(pages, start=1):
        try:
            result = service.recognize_page(page, page_number=page_number)
            results.append(result)
            page_text.append(result.text or "")
        except Exception as exc:  # retain this page/document as an explicit failure
            page_text.append("")
            failures.append({"stage": "recognition", "page": page_number, "error_type": type(exc).__name__})
    return results, page_text, failures


def _tax_prediction(fields: dict[str, Any]) -> tuple[Any, bool]:
    explicit = fields.get("total_tax", {})
    if isinstance(explicit, dict) and explicit.get("value") not in (None, ""):
        return explicit.get("value"), bool(explicit.get("needs_human_review", True))
    values = []
    reviews = []
    for name in ("cgst", "sgst", "igst"):
        item = fields.get(name, {})
        value = item.get("value") if isinstance(item, dict) else item
        if value not in (None, ""):
            try:
                values.append(Decimal(str(value).replace(",", "")))
                reviews.append(bool(item.get("needs_human_review", True)) if isinstance(item, dict) else False)
            except (InvalidOperation, ValueError):
                continue
    if not values:
        return None, True
    return f"{sum(values, Decimal('0')).quantize(Decimal('0.01')):.2f}", any(reviews)


def _ranker_field_map(extracted: dict[str, Any]) -> dict[str, dict[str, Any]]:
    source = extracted.get("fields", {})
    output: dict[str, dict[str, Any]] = {}
    for name in TARGET_FIELDS:
        detail = source.get(name, {})
        output[name] = {
            "value": detail.get("value") if isinstance(detail, dict) else None,
            "needs_human_review": bool(detail.get("needs_human_review", True)) if isinstance(detail, dict) else True,
        }
    tax, tax_review = _tax_prediction(source)
    output["total_tax"] = {"value": tax, "needs_human_review": tax_review}
    return output


def _field_conditions(quality_rows: list[dict[str, Any]], thresholds: QualityThresholds) -> list[str]:
    if not quality_rows:
        return ["unavailable"]
    conditions: set[str] = set()
    for row in quality_rows:
        if row["short_side_px"] < thresholds.low_resolution_short_side_px:
            conditions.add("low_resolution")
        if row["laplacian_variance_blur_indicator"] < thresholds.blur_laplacian_variance_below:
            conditions.add("blur_indicator_low")
        if row["contrast_std_0_255"] < thresholds.low_contrast_std:
            conditions.add("low_contrast")
        if row["tile_mean_illumination_std_0_255"] >= thresholds.uneven_illumination_std:
            conditions.add("uneven_illumination_indicator_high")
        if row["high_frequency_residual_mad_0_255"] >= thresholds.high_noise_mad:
            conditions.add("high_frequency_residual_high")
        angle = abs(float(row["skew_angle_deg"]))
        if (
            float(row["skew_confidence_heuristic"]) >= thresholds.minimum_skew_confidence
            and thresholds.minimum_deskew_angle_deg <= angle <= thresholds.maximum_deskew_angle_deg
        ):
            conditions.add("skew_indicator_detected")
    return sorted(conditions) if conditions else ["clean_by_configured_heuristics"]


def _failure_arm(latency_ms: float, stage: str, error_type: str) -> dict[str, Any]:
    return {
        "recognized_text": "",
        "fields": _empty_field_map(),
        "latency_ms": latency_ms,
        "failed": True,
        "failure_codes": [f"{stage}:{error_type}"],
        "page_count": 0,
        "processed_pages": 0,
        "failed_pages": [],
        "stage_latency_ms": {},
    }


def _run_one_document(
    document: LocalDocument,
    service: Any,
    adaptive_config: AdaptiveConfig,
    field_config: FieldExtractionConfig,
    pdf_dpi: int,
    document_key: str,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Return private metrics input and original-image quality observations."""
    try:
        payload = document.path.read_bytes()
    except Exception as exc:
        baseline = _failure_arm(0.0, "input_read", type(exc).__name__)
        adaptive = _failure_arm(0.0, "input_read", type(exc).__name__)
        ranker = _failure_arm(0.0, "input_read", type(exc).__name__)
        return ({
            "document_key": document_key,
            "document_origin": document.origin,
            "document_type": document.document_type,
            "split": document.split,
            "quality_conditions": ["unavailable"],
            "ground_truth_text": document.reference_text,
            "ground_truth_fields": document.ground_truth_fields,
            "arms": {ARM_BASELINE: baseline, ARM_ADAPTIVE: adaptive, ARM_RANKER: ranker},
            "page_counts_aligned": False,
        }, [])

    baseline_started = time.perf_counter()
    baseline_errors: list[dict[str, Any]] = []
    baseline_pages: list[np.ndarray] = []
    baseline_results: list[OCRResult] = []
    baseline_text_pages: list[str] = []
    baseline_fields = _empty_field_map()
    try:
        baseline_pages = preprocess_document(payload, document.path.suffix.lower())
        if not baseline_pages:
            baseline_errors.append({"stage": "baseline_preprocess", "page": None, "error_type": "NoPages"})
        baseline_results, baseline_text_pages, recognition_errors = _recognize_pages(baseline_pages, service)
        baseline_errors.extend(recognition_errors)
        invoice = extract_invoice(baseline_results, document.document_id)
        baseline_fields = _legacy_field_map(invoice)
    except Exception as exc:
        baseline_errors.append({"stage": "preprocess_or_extract", "page": None, "error_type": type(exc).__name__})
    baseline_latency = (time.perf_counter() - baseline_started) * 1000.0
    baseline_arm = {
        "recognized_text": "\n".join(baseline_text_pages),
        "fields": baseline_fields,
        "latency_ms": baseline_latency,
        "failed": bool(baseline_errors),
        "failure_codes": [f"{item['stage']}:{item['error_type']}" + (f":page{item['page']}" if item.get("page") else "") for item in baseline_errors],
        "page_count": len(baseline_pages),
        "processed_pages": len(baseline_results),
        "failed_pages": [item["page"] for item in baseline_errors if item.get("page")],
        "stage_latency_ms": {"preprocessing_and_recognition_and_extraction": baseline_latency},
    }

    shared_adaptive_errors: list[dict[str, Any]] = []
    adaptive_extractor_errors: list[dict[str, Any]] = []
    ranker_extractor_errors: list[dict[str, Any]] = []
    adaptive_results: list[Any] = []
    adaptive_pages: list[np.ndarray] = []
    adaptive_ocr_results: list[OCRResult] = []
    adaptive_text_pages: list[str] = []
    quality_rows: list[dict[str, Any]] = []
    adaptive_legacy_fields = _empty_field_map()
    experimental_fields = _empty_field_map()
    adaptive_preprocess_ms = adaptive_ocr_ms = legacy_extract_ms = ranker_extract_ms = 0.0
    fallback_pages = 0
    preprocess_started = time.perf_counter()
    try:
        adaptive_results = adaptive_preprocess_document(payload, document.path.suffix.lower(), adaptive_config, pdf_dpi)
    except Exception as exc:
        adaptive_preprocess_ms = (time.perf_counter() - preprocess_started) * 1000.0
        shared_adaptive_errors.append({"stage": "adaptive_preprocess", "page": None, "error_type": type(exc).__name__})
    else:
        adaptive_preprocess_ms = (time.perf_counter() - preprocess_started) * 1000.0
        adaptive_pages = [item.processed_image for item in adaptive_results]
        quality_rows = [item.quality_before for item in adaptive_results]
        fallback_pages = sum(bool(item.fallback_used) for item in adaptive_results)
        ocr_started = time.perf_counter()
        try:
            adaptive_ocr_results, adaptive_text_pages, recognition_errors = _recognize_pages(adaptive_pages, service)
            shared_adaptive_errors.extend(recognition_errors)
        except Exception as exc:
            shared_adaptive_errors.append({"stage": "adaptive_recognition", "page": None, "error_type": type(exc).__name__})
        adaptive_ocr_ms = (time.perf_counter() - ocr_started) * 1000.0
        if not adaptive_results:
            shared_adaptive_errors.append({"stage": "adaptive_preprocess", "page": None, "error_type": "NoPages"})

    if adaptive_results:
        try:
            extraction_started = time.perf_counter()
            adaptive_invoice = extract_invoice(adaptive_ocr_results, document.document_id)
            adaptive_legacy_fields = _legacy_field_map(adaptive_invoice)
            legacy_extract_ms = (time.perf_counter() - extraction_started) * 1000.0
        except Exception as exc:
            adaptive_extractor_errors.append({"stage": "production_field_extraction", "page": None, "error_type": type(exc).__name__})
        try:
            ranker_started = time.perf_counter()
            extracted = extract_invoice_fields(adaptive_ocr_results, field_config)
            experimental_fields = _ranker_field_map(extracted)
            ranker_extract_ms = (time.perf_counter() - ranker_started) * 1000.0
        except Exception as exc:
            ranker_extractor_errors.append({"stage": "experimental_field_extraction", "page": None, "error_type": type(exc).__name__})

    if not adaptive_results:
        adaptive_pages = []
    quality_conditions = _field_conditions(quality_rows, adaptive_config.quality)
    adaptive_errors = [*shared_adaptive_errors, *adaptive_extractor_errors]
    ranker_errors = [*shared_adaptive_errors, *ranker_extractor_errors]
    adaptive_arm = {
        "recognized_text": "\n".join(adaptive_text_pages),
        "fields": adaptive_legacy_fields,
        "latency_ms": adaptive_preprocess_ms + adaptive_ocr_ms + legacy_extract_ms,
        "failed": bool(adaptive_errors),
        "failure_codes": [f"{item['stage']}:{item['error_type']}" + (f":page{item['page']}" if item.get("page") else "") for item in adaptive_errors],
        "page_count": len(adaptive_pages),
        "processed_pages": len(adaptive_ocr_results),
        "failed_pages": [item["page"] for item in adaptive_errors if item.get("page")],
        "fallback_pages": fallback_pages,
        "stage_latency_ms": {
            "adaptive_preprocessing": adaptive_preprocess_ms,
            "recognition_shared_with_ranker": adaptive_ocr_ms,
            "production_field_extraction": legacy_extract_ms,
        },
    }
    ranker_arm = {
        **adaptive_arm,
        "fields": experimental_fields,
        "failed": bool(ranker_errors),
        "failure_codes": [f"{item['stage']}:{item['error_type']}" + (f":page{item['page']}" if item.get("page") else "") for item in ranker_errors],
        "failed_pages": [item["page"] for item in ranker_errors if item.get("page")],
        "latency_ms": adaptive_preprocess_ms + adaptive_ocr_ms + ranker_extract_ms,
        "stage_latency_ms": {
            "adaptive_preprocessing": adaptive_preprocess_ms,
            "recognition_shared_with_production_extractor": adaptive_ocr_ms,
            "experimental_field_extraction": ranker_extract_ms,
        },
    }
    record = {
        "document_key": document_key,
        "document_origin": document.origin,
        "document_type": document.document_type,
        "split": document.split,
        "quality_conditions": quality_conditions,
        "ground_truth_text": document.reference_text,
        "ground_truth_fields": document.ground_truth_fields,
        "arms": {ARM_BASELINE: baseline_arm, ARM_ADAPTIVE: adaptive_arm, ARM_RANKER: ranker_arm},
        "page_counts_aligned": len(baseline_pages) == len(adaptive_pages),
    }
    return record, quality_rows


def _per_document_metrics(record: dict[str, Any], arm_name: str) -> dict[str, Any]:
    arm = record["arms"][arm_name]
    reference = record["ground_truth_text"]
    hypothesis = arm.get("recognized_text") or ""
    char_edits, char_count = character_error_counts(reference, hypothesis)
    word_edits, word_count = word_error_counts(reference, hypothesis)
    truth = record["ground_truth_fields"]
    predictions = arm.get("fields", {})
    matches: dict[str, bool | None] = {}
    available = 0
    correct = 0
    for field in TARGET_FIELDS:
        expected = truth.get(field)
        if expected in (None, ""):
            matches[field] = None
            continue
        available += 1
        detail = predictions.get(field, {})
        actual = detail.get("value") if isinstance(detail, dict) else detail
        is_match = actual not in (None, "") and _canonical(field, actual) == _canonical(field, expected)
        matches[field] = bool(is_match)
        correct += int(is_match)
    return {
        "cer": char_edits / char_count,
        "wer": word_edits / word_count,
        "field_exact_accuracy": correct / available if available else None,
        "field_comparisons": available,
        "field_exact_matches": correct,
        "field_matches": matches,
        "total_extraction_accuracy": matches.get("total_amount"),
        "latency_ms": arm.get("latency_ms"),
        "failed": bool(arm.get("failed")),
        "failure_codes": list(arm.get("failure_codes", [])),
        "page_count": arm.get("page_count", 0),
        "processed_pages": arm.get("processed_pages", 0),
        "failed_pages": list(arm.get("failed_pages", [])),
    }


def _bootstrap_mean_ci(values: list[float], seed: int) -> dict[str, Any]:
    count = len(values)
    if count < MIN_SUBGROUP_N:
        return {"n_pairs": count, "ci95_low": None, "ci95_high": None, "method": "not_estimated_below_minimum_n", "minimum_n": MIN_SUBGROUP_N}
    array = np.asarray(values, dtype=np.float64)
    rng = np.random.default_rng(seed)
    means = np.empty(BOOTSTRAP_REPLICATES, dtype=np.float64)
    start = 0
    while start < BOOTSTRAP_REPLICATES:
        size = min(128, BOOTSTRAP_REPLICATES - start)
        indices = rng.integers(0, count, size=(size, count))
        means[start:start + size] = array[indices].mean(axis=1)
        start += size
    low, high = np.quantile(means, [0.025, 0.975])
    return {
        "n_pairs": count,
        "ci95_low": float(low),
        "ci95_high": float(high),
        "method": f"paired_document_bootstrap_percentile_{BOOTSTRAP_REPLICATES}_replicates",
        "minimum_n": MIN_SUBGROUP_N,
    }


def _paired_comparison(records: list[dict[str, Any]], candidate_arm: str) -> dict[str, Any]:
    metric_values: dict[str, list[float]] = {
        "cer": [], "wer": [], "field_exact_accuracy": [], "total_extraction_accuracy": [],
        "latency_ms": [], "failure_indicator": [],
    }
    for record in records:
        base = _per_document_metrics(record, ARM_BASELINE)
        candidate = _per_document_metrics(record, candidate_arm)
        for metric in ("cer", "wer", "field_exact_accuracy", "total_extraction_accuracy", "latency_ms"):
            left, right = base.get(metric), candidate.get(metric)
            if left is not None and right is not None:
                metric_values[metric].append(float(right) - float(left))
        metric_values["failure_indicator"].append(float(candidate["failed"]) - float(base["failed"]))
    result = {}
    for index, (metric, values) in enumerate(metric_values.items()):
        uncertainty = _bootstrap_mean_ci(values, seed=0x9E10 + index + zlib.crc32(candidate_arm.encode("utf-8")))
        result[metric] = {
            "direction": "candidate_minus_baseline",
            "mean_paired_delta": float(np.mean(values)) if values else None,
            **uncertainty,
        }
    return result


def _arm_aggregate(records: list[dict[str, Any]], arm_name: str) -> dict[str, Any]:
    inputs = [{
        "arm": record["arms"][arm_name],
        "ground_truth_text": record["ground_truth_text"],
        "ground_truth_fields": record["ground_truth_fields"],
    } for record in records]
    summary = evaluate_arm(inputs, fields=list(TARGET_FIELDS))
    total = summary["per_field"]["total_amount"]
    summary["total_extraction_accuracy"] = total["candidate_exact_match_accuracy"]
    summary["total_labeled_documents"] = total["documents_scored"]
    summary["total_exact_matches"] = total["candidate_exact"]
    return summary


def _summarize_group(records: list[dict[str, Any]], *, overall: bool = False) -> dict[str, Any]:
    n = len(records)
    if not overall and n < MIN_SUBGROUP_N:
        return {
            "document_count": n,
            "metric_status": "suppressed_low_n",
            "minimum_n_for_subgroup_metrics": MIN_SUBGROUP_N,
            "note": "Only the count is reported for this subgroup; no subgroup accuracy summary is shown below the prespecified minimum.",
        }
    return {
        "document_count": n,
        "metric_status": "reported_point_estimates",
        "minimum_n_for_subgroup_metrics": MIN_SUBGROUP_N,
        "metrics_by_arm": {arm: _arm_aggregate(records, arm) for arm in ARM_NAMES},
        "paired_differences_vs_baseline": {
            arm: _paired_comparison(records, arm) for arm in (ARM_ADAPTIVE, ARM_RANKER)
        },
        "uncertainty_note": (
            "95% percentile bootstrap intervals resample paired documents, use macro per-document deltas, and are suppressed for fewer than 5 pairs."
            if n >= MIN_SUBGROUP_N else
            "Point estimates only; fewer than 5 paired documents, so no confidence interval is reported."
        ),
    }


def _all_summaries(records: list[dict[str, Any]]) -> dict[str, Any]:
    type_groups: dict[str, list[dict[str, Any]]] = {}
    quality_groups: dict[str, list[dict[str, Any]]] = {}
    for record in records:
        type_groups.setdefault(record["document_type"], []).append(record)
        for condition in record["quality_conditions"]:
            quality_groups.setdefault(condition, []).append(record)
    return {
        "overall": _summarize_group(records, overall=True),
        "by_document_type": {key: _summarize_group(value) for key, value in sorted(type_groups.items())},
        "by_quality_condition": {key: _summarize_group(value) for key, value in sorted(quality_groups.items())},
    }


def _redacted_document_rows(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    output = []
    for record in records:
        arm_metrics = {arm: _per_document_metrics(record, arm) for arm in ARM_NAMES}
        paired = {}
        for arm in (ARM_ADAPTIVE, ARM_RANKER):
            paired[arm] = {}
            for metric in ("cer", "wer", "field_exact_accuracy", "total_extraction_accuracy", "latency_ms"):
                base_value = arm_metrics[ARM_BASELINE].get(metric)
                compare_value = arm_metrics[arm].get(metric)
                paired[arm][metric] = (
                    float(compare_value) - float(base_value)
                    if base_value is not None and compare_value is not None else None
                )
        output.append({
            "document_key": record["document_key"],
            "document_origin": record["document_origin"],
            "document_type": record["document_type"],
            "split": record["split"],
            "quality_conditions": record["quality_conditions"],
            "page_counts_aligned": record["page_counts_aligned"],
            "arms": arm_metrics,
            "paired_differences_candidate_minus_baseline": paired,
        })
    return output


def _package_version(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def _runtime_environment() -> dict[str, Any]:
    usage = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    peak_rss_bytes = int(usage if platform.system() == "Darwin" else usage * 1024)
    return {
        "python_version": platform.python_version(),
        "platform": platform.platform(),
        "numpy_version": np.__version__,
        "opencv_version": cv2.__version__,
        "paddleocr_version": _package_version("paddleocr"),
        "paddlepaddle_version": _package_version("paddlepaddle"),
        "pdf2image_version": _package_version("pdf2image"),
        "pillow_version": _package_version("Pillow"),
        "poppler_pdftoppm_available": shutil.which("pdftoppm") is not None,
        "process_peak_rss_bytes_including_warmup": peak_rss_bytes,
    }


def _warm_recognizer(service: Any, adaptive_config: AdaptiveConfig) -> dict[str, Any]:
    """Warm both input paths on a generated smoke page, never on private data."""
    fixture = existing_project_fixture_sample().image
    started = time.perf_counter()
    try:
        baseline = preprocess_document(_encode_image_for_warmup(fixture), ".png")
        service.recognize_page(baseline[0], page_number=1)
        adaptive = adaptive_preprocess_image(fixture.copy(), adaptive_config)
        service.recognize_page(adaptive.processed_image, page_number=1)
        return {
            "status": "passed",
            "recognition_calls": 2,
            "elapsed_ms": (time.perf_counter() - started) * 1000,
            "uses_synthetic_fixture_not_dataset_documents": True,
            "excluded_from_document_latency": True,
        }
    except Exception as exc:
        return {
            "status": "failed",
            "recognition_calls_before_failure": None,
            "elapsed_ms": (time.perf_counter() - started) * 1000,
            "error_type": type(exc).__name__,
            "uses_synthetic_fixture_not_dataset_documents": True,
            "excluded_from_document_latency": True,
        }


def _encode_image_for_warmup(image: np.ndarray) -> bytes:
    ok, encoded = cv2.imencode(".png", image)
    if not ok:
        raise RuntimeError("synthetic warm-up image encoding failed")
    return encoded.tobytes()


def _quality_thresholds_summary(thresholds: QualityThresholds) -> dict[str, Any]:
    return asdict(thresholds)


def run_local_benchmark(
    validation: DatasetValidation,
    *,
    split: str,
    service: Any | None = None,
) -> tuple[dict[str, Any], str]:
    if not validation.valid:
        raise ValueError("cannot run OCR benchmark on an invalid local dataset")
    origins = {document.origin for document in validation.documents}
    if len(origins) != 1:
        raise ValueError("a benchmark split must contain either real documents or fixtures, not a mixture")
    document_origin = next(iter(origins))
    config_payload, adaptive_config, field_config, config_hash = load_frozen_settings()
    thresholds = adaptive_config.quality
    service = service or InvoiceOCRService(lang=str(config_payload["recognizer_language"]))
    warmup = _warm_recognizer(service, adaptive_config)
    documents = sorted(validation.documents, key=lambda item: item.document_id)
    records: list[dict[str, Any]] = []
    for index, document in enumerate(documents, start=1):
        key = f"doc-{index:04d}"
        record, _quality_rows = _run_one_document(
            document, service, adaptive_config, field_config,
            int(config_payload["pdf_dpi"]), key,
        )
        records.append(record)
        print(json.dumps({
            "event": "document_complete",
            "document": key,
            "count": index,
            "total": len(documents),
            "failed_arms": [arm for arm in ARM_NAMES if record["arms"][arm]["failed"]],
        }), flush=True)

    summaries = _all_summaries(records)
    report_rows = _redacted_document_rows(records)
    any_failure = any(record["arms"][arm]["failed"] for record in records for arm in ARM_NAMES)
    type_counts = Counter(document.document_type for document in documents)
    extension_counts = Counter(document.path.suffix.lower() for document in documents)
    report = {
        "experiment_id": "phase9e1_local_real_document_ocr_validation",
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "status": "completed_with_document_failures" if any_failure else "completed",
        "data_kind": "locally_supplied_real_documents" if document_origin == "real" else "fixture_workflow_test_only",
        "document_origin": document_origin,
        "real_document_evaluation_performed": document_origin == "real",
        "selected_split": split,
        "document_count": len(records),
        "document_type_counts": dict(sorted(type_counts.items())),
        "file_extension_counts": dict(sorted(extension_counts.items())),
        "data_privacy": {
            "raw_documents_copied": False,
            "raw_documents_uploaded": False,
            "network_document_transfer": False,
            "ocr_text_serialized": False,
            "ground_truth_text_serialized": False,
            "predicted_field_values_serialized": False,
            "source_paths_serialized": False,
            "original_document_ids_serialized": False,
            "per_document_key_rule": "Documents are sorted by private document_id and emitted as doc-0001, doc-0002, ...; map keys by sorting the local CSV identically.",
            "benchmark_output_location_policy": "The CLI requires results outside both the source checkout and data root.",
        },
        "recognizer": {
            "name": "existing application InvoiceOCRService / pretrained PaddleOCR English model",
            "paddleocr_version": _package_version("paddleocr"),
            "paddlepaddle_version": _package_version("paddlepaddle"),
            "same_service_instance_all_documents_and_arms": True,
            "same_pages_and_document_order_for_matched_arms": True,
            "recognition_model_trained_or_finetuned": False,
            "warmup": warmup,
        },
        "runtime_environment": _runtime_environment(),
        "frozen_protocol": {
            "protocol_version": config_payload["protocol_version"],
            "frozen_config_sha256": config_hash,
            "source_code_sha256": _source_hashes(),
            "pdf_dpi": config_payload["pdf_dpi"],
            "quality_thresholds": _quality_thresholds_summary(thresholds),
            "adaptive_preprocessing_config": asdict(adaptive_config),
            "field_extraction_config": asdict(field_config),
            "selected_split_only": split,
            "minimum_subgroup_n": MIN_SUBGROUP_N,
            "bootstrap_replicates": BOOTSTRAP_REPLICATES,
            "cli_threshold_overrides": False,
        },
        "arms": {
            ARM_BASELINE: "Existing production preprocess_document + production extract_invoice.",
            ARM_ADAPTIVE: "Phase 9D adaptive_preprocess_document + same production extract_invoice.",
            ARM_RANKER: "Same adaptive OCR output + Phase 9D extract_invoice_fields candidate ranker; secondary comparison.",
        },
        "method_notes": [
            "Baseline and adaptive arms read the same local source bytes and use one InvoiceOCRService instance, language, and PaddleOCR model.",
            "The baseline vs adaptive-production-extractor comparison isolates preprocessing while holding field extraction fixed.",
            "The adaptive ranker arm reuses the adaptive OCR results; its results are secondary and do not alter the preprocessing comparison.",
            "Text metrics are micro CER/WER from the inherited NFKC, case-folded, whitespace-normalized edit metrics.",
            "Field candidate exact match scores values even when review is requested; review-gated accepted accuracy is also available from inherited summaries.",
            "The annotated tax field maps to explicit total-tax extraction; if that is absent, component CGST/SGST/IGST amounts are summed when available.",
            "PDF pages are rendered at the frozen DPI in original order. A failed page remains an empty-text contribution and a document failure.",
            "Quality conditions are heuristic tags from original decoded pages; overlapping quality groups are not independent samples.",
            "Subgroup metric tables require at least 5 documents; smaller groups report counts only.",
            "Bootstrap intervals are paired-document percentile intervals for macro per-document deltas, not proof of generalization.",
            "The final split must not be used to change preprocessing thresholds, candidate weights, or review gates.",
        ],
        "summaries": summaries,
        "documents": report_rows,
        "limitations": [
            "Any conclusion applies only to the supplied authorized documents, annotations, selected split, and exact frozen source/config hashes.",
            "A small or non-representative dataset cannot establish expected production accuracy or generalization.",
            "This benchmark does not modify or integrate the experimental pipeline into application behavior.",
            "OCR and extraction outputs are intentionally omitted from report artifacts to reduce exposure of sensitive document content.",
        ],
    }
    markdown = render_markdown_report(report)
    return report, markdown


def _format_pct(value: Any) -> str:
    return "—" if value is None else f"{float(value):.2%}"


def _format_ms(value: Any) -> str:
    return "—" if value is None else f"{float(value):.1f}"


def _format_exact(value: Any) -> str:
    if value is None:
        return "not labeled"
    return "exact" if bool(value) else "miss"


def render_markdown_report(report: dict[str, Any]) -> str:
    summaries = report["summaries"]
    overall = summaries["overall"]
    lines = [
        "# Phase 9E.1 — Local OCR Benchmark Results",
        "",
        f"- **Status:** `{report['status']}`",
        f"- **Selected split:** `{report['selected_split']}`",
        f"- **Documents:** {report['document_count']}",
        f"- **Created (UTC):** `{report['created_at_utc']}`",
        f"- **Frozen config SHA-256:** `{report['frozen_protocol']['frozen_config_sha256']}`",
        "- **Privacy:** No source paths, original IDs, OCR text, ground-truth text, or predicted field values are written to this report.",
        "",
        "## Aggregate outcomes",
        "",
        "| Arm | CER | WER | Field exact match | Total exact match | Mean latency (ms) | Failure rate |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for arm in ARM_NAMES:
        metrics = overall["metrics_by_arm"][arm]
        lines.append(
            f"| `{arm}` | {_format_pct(metrics['character_error_rate_micro'])} | {_format_pct(metrics['word_error_rate_micro'])} | "
            f"{_format_pct(metrics['field_candidate_exact_match_micro'])} | {_format_pct(metrics['total_extraction_accuracy'])} | "
            f"{_format_ms(metrics['mean_latency_ms'])} | {_format_pct(metrics['failure_rate'])} |"
        )
    lines.extend([
        "",
        "Field exact-match and total exact-match use only the non-empty annotated labels for their denominators. A blank annotation is unavailable and is not imputed.",
        "",
        "## Paired differences versus baseline",
        "",
        "Deltas are candidate minus baseline; negative is lower error/latency/failure, positive is higher exact accuracy. 95% intervals are shown only for at least 5 paired documents.",
        "",
        "| Candidate arm | Metric | Mean paired delta | 95% CI | Paired n |",
        "|---|---|---:|---:|---:|",
    ])
    for arm in (ARM_ADAPTIVE, ARM_RANKER):
        for metric in ("cer", "wer", "field_exact_accuracy", "total_extraction_accuracy", "latency_ms", "failure_indicator"):
            item = overall["paired_differences_vs_baseline"][arm][metric]
            delta = item["mean_paired_delta"]
            delta_text = "—" if delta is None else f"{delta:+.5f}"
            ci = "not estimated" if item["ci95_low"] is None else f"[{item['ci95_low']:+.5f}, {item['ci95_high']:+.5f}]"
            lines.append(f"| `{arm}` | `{metric}` | {delta_text} | {ci} | {item['n_pairs']} |")
    lines.extend([
        "",
        "## Per-document paired outcomes",
        "",
        "Document keys are deterministic pseudonyms: sort the private annotation CSV by `document_id` and number from 1 to map the rows locally. No file names or raw values are emitted.",
        "",
        "| Document | Type | Quality tags | Baseline CER | Adaptive CER | Δ CER | Baseline field exact | Adaptive field exact | Baseline total | Adaptive total | Baseline ms | Adaptive ms | Failed arms |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|",
    ])
    for row in report["documents"]:
        base = row["arms"][ARM_BASELINE]
        adaptive = row["arms"][ARM_ADAPTIVE]
        delta = row["paired_differences_candidate_minus_baseline"][ARM_ADAPTIVE]["cer"]
        delta_text = "—" if delta is None else f"{delta:+.5f}"
        failed = [name for name, values in row["arms"].items() if values["failed"]]
        lines.append(
            f"| {row['document_key']} | {row['document_type']} | {', '.join(row['quality_conditions'])} | {_format_pct(base['cer'])} | "
            f"{_format_pct(adaptive['cer'])} | {delta_text} | {_format_pct(base['field_exact_accuracy'])} | "
            f"{_format_pct(adaptive['field_exact_accuracy'])} | {_format_exact(base['total_extraction_accuracy'])} | {_format_exact(adaptive['total_extraction_accuracy'])} | "
            f"{_format_ms(base['latency_ms'])} | {_format_ms(adaptive['latency_ms'])} | {', '.join(failed) if failed else 'none'} |"
        )
    lines.extend(["", "## Subgroups", "", "### By document type", ""])
    for group, item in summaries["by_document_type"].items():
        lines.append(f"- **{group}:** n={item['document_count']}, status=`{item['metric_status']}`")
    lines.extend(["", "### By image-quality condition", ""])
    for group, item in summaries["by_quality_condition"].items():
        lines.append(f"- **{group}:** n={item['document_count']}, status=`{item['metric_status']}`")
    lines.extend([
        "",
        "## Interpretation and caveats",
        "",
        "These measurements describe only this supplied set. The report does not automatically label either pipeline superior. Review paired deltas, intervals, failures, sample composition, and the frozen config/source hashes before drawing any conclusion.",
        "",
        "See the acquisition guide and protocol for annotation rules, field mappings, and privacy controls. This report intentionally contains no OCR transcript or predicted financial amount.",
        "",
    ])
    return "\n".join(lines)
