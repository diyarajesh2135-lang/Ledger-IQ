"""Three-arm OCR comparison; production services are imported but not edited."""
from __future__ import annotations

import time
from typing import Any

import numpy as np

from app.models.invoice_schemas import InvoiceData
from app.services.invoice_extraction_service import extract_invoice
from app.services.invoice_ocr_service import InvoiceOCRService
from app.services.invoice_preprocessing_service import preprocess_image
from experiments.ocr_phase9d.adaptive import AdaptiveConfig, adaptive_preprocess_image
from experiments.ocr_phase9d.field_extraction import FieldExtractionConfig, extract_invoice_fields

_FIELDS = ("vendor", "invoice_number", "invoice_date", "subtotal", "cgst", "sgst", "igst", "total_tax", "total_amount", "currency")


def _legacy_field_map(invoice: InvoiceData) -> dict[str, dict[str, Any]]:
    output = {}
    for name in _FIELDS:
        value = getattr(invoice, name, None)
        if hasattr(value, "isoformat"):
            value = value.isoformat()
        confidence = invoice.field_confidence.get(name)
        output[name] = {
            "value": value,
            "needs_human_review": value is None,
            "legacy_confidence": confidence.confidence if confidence is not None else None,
        }
    return output


def compare_image_arms(
    image: np.ndarray,
    invoice_id: str,
    ocr_service: InvoiceOCRService | None = None,
    adaptive_config: AdaptiveConfig | None = None,
    field_config: FieldExtractionConfig | None = None,
) -> dict[str, Any]:
    """Run all arms with one shared recognition engine instance and report trace/timing."""
    if not isinstance(image, np.ndarray) or image.size == 0:
        raise ValueError("compare_image_arms requires a non-empty original image")
    service = ocr_service or InvoiceOCRService()
    original = image.copy()
    arms: dict[str, Any] = {}

    start = time.perf_counter()
    baseline_input = preprocess_image(original.copy())
    baseline_preprocess_ms = (time.perf_counter() - start) * 1000
    start = time.perf_counter()
    baseline_ocr = service.recognize_page(baseline_input, page_number=1)
    baseline_ocr_ms = (time.perf_counter() - start) * 1000
    start = time.perf_counter()
    baseline_invoice = extract_invoice([baseline_ocr], invoice_id)
    baseline_extract_ms = (time.perf_counter() - start) * 1000
    arms["baseline_production_preprocess_plus_production_extractor"] = {
        "recognized_text": baseline_ocr.text,
        "fields": _legacy_field_map(baseline_invoice),
        "arithmetic_validation": None,
        "latency_ms": baseline_preprocess_ms + baseline_ocr_ms + baseline_extract_ms,
        "stage_latency_ms": {"preprocessing": baseline_preprocess_ms, "recognition": baseline_ocr_ms, "field_extraction": baseline_extract_ms},
        "failed": False,
    }

    start = time.perf_counter()
    adaptive = adaptive_preprocess_image(original.copy(), adaptive_config)
    adaptive_preprocess_ms = (time.perf_counter() - start) * 1000
    adaptive_image = adaptive.processed_image.copy()
    start = time.perf_counter()
    adaptive_ocr = service.recognize_page(adaptive_image, page_number=1)
    adaptive_ocr_ms = (time.perf_counter() - start) * 1000
    start = time.perf_counter()
    adaptive_legacy = extract_invoice([adaptive_ocr], invoice_id)
    adaptive_legacy_ms = (time.perf_counter() - start) * 1000
    arms["adaptive_preprocess_plus_production_extractor"] = {
        "recognized_text": adaptive_ocr.text,
        "fields": _legacy_field_map(adaptive_legacy),
        "arithmetic_validation": None,
        "latency_ms": adaptive_preprocess_ms + adaptive_ocr_ms + adaptive_legacy_ms,
        "stage_latency_ms": {"preprocessing": adaptive_preprocess_ms, "recognition": adaptive_ocr_ms, "field_extraction": adaptive_legacy_ms},
        "failed": False,
    }

    start = time.perf_counter()
    experimental = extract_invoice_fields([adaptive_ocr], field_config)
    experimental_ms = (time.perf_counter() - start) * 1000
    experimental_fields = {
        name: {
            "value": detail.get("value"),
            "needs_human_review": detail.get("needs_human_review", True),
            "score": detail.get("score"),
            "status": detail.get("status"),
            "review_reasons": detail.get("review_reasons", []),
        }
        for name, detail in experimental["fields"].items()
    }
    arms["adaptive_preprocess_plus_experimental_field_ranker"] = {
        "recognized_text": adaptive_ocr.text,
        "fields": experimental_fields,
        "arithmetic_validation": experimental["arithmetic_validation"],
        "field_score_details": experimental,
        "latency_ms": adaptive_preprocess_ms + adaptive_ocr_ms + experimental_ms,
        "stage_latency_ms": {"preprocessing": adaptive_preprocess_ms, "recognition_shared_with_adaptive_legacy": adaptive_ocr_ms, "field_extraction": experimental_ms},
        "failed": False,
    }
    return {
        "invoice_id": invoice_id,
        "same_ocr_service_instance_for_all_arms": True,
        "baseline_preprocessing": {
            "pipeline": "existing preprocess_image: resize-down-to-2400, grayscale, Gaussian blur, CLAHE, Otsu threshold, skew rotation",
            "output_shape": list(baseline_input.shape),
        },
        "adaptive_preprocessing": {
            "operations": adaptive.operations,
            "fallback_used": adaptive.fallback_used,
            "fallback_reason": adaptive.fallback_reason,
            "quality_before": adaptive.quality_before,
            "quality_after": adaptive.quality_after,
            "config": adaptive.config,
            "perspective_correction_enabled": False,
            "original_preserved": bool(np.array_equal(original, adaptive.original_image)),
            "output_shape": list(adaptive_image.shape),
        },
        "arms": arms,
    }
