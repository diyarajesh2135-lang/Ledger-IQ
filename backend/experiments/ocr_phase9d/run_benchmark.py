"""Run matched OCR/preprocessing/extraction comparisons with a shared PaddleOCR engine.

Examples:
  PYTHONPATH=backend python -m experiments.ocr_phase9d.run_benchmark --source both
  PYTHONPATH=backend python -m experiments.ocr_phase9d.run_benchmark --source sroie --data-root /authorized/SROIE --split trainval
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import resource
import sys
import time
from typing import Any

import cv2
import numpy as np

from app.services.invoice_ocr_service import InvoiceOCRService
from app.services.invoice_preprocessing_service import preprocess_image
from experiments.ocr_phase9d.adaptive import adaptive_preprocess_image
from experiments.ocr_phase9d.baseline import compare_image_arms
from experiments.ocr_phase9d.dataset import (
    OCRBenchmarkSample,
    existing_project_fixture_sample,
    load_sroie_samples,
    synthetic_degradation_samples,
)
from experiments.ocr_phase9d.metrics import evaluate_arm

ARM_NAMES = (
    "baseline_production_preprocess_plus_production_extractor",
    "adaptive_preprocess_plus_production_extractor",
    "adaptive_preprocess_plus_experimental_field_ranker",
)


def _package_version(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def _sample_groups(samples: list[OCRBenchmarkSample]) -> dict[str, list[OCRBenchmarkSample]]:
    groups: dict[str, list[OCRBenchmarkSample]] = {}
    for sample in samples:
        groups.setdefault(sample.source_kind, []).append(sample)
    return groups


def _run_samples(samples: list[OCRBenchmarkSample], service: InvoiceOCRService) -> list[dict[str, Any]]:
    results = []
    for sample_index, sample in enumerate(samples, start=1):
        started = time.perf_counter()
        record: dict[str, Any] = {
            "sample_id": sample.sample_id,
            "source_kind": sample.source_kind,
            "condition": sample.condition,
            "source_reference": sample.source_reference,
            "image_shape": list(sample.image.shape),
            "ground_truth_text": sample.ground_truth_text,
            "ground_truth_fields": sample.ground_truth_fields,
        }
        try:
            comparison = compare_image_arms(sample.image, sample.sample_id, ocr_service=service)
            record["comparison"] = comparison
            for name in ARM_NAMES:
                record[name] = comparison["arms"][name]
        except Exception as exc:
            record["comparison_error"] = f"{type(exc).__name__}: {exc}"
            for name in ARM_NAMES:
                record[name] = {"recognized_text": None, "fields": {}, "latency_ms": None, "failed": True, "error": record["comparison_error"]}
        record["wall_clock_ms_including_wrapper"] = (time.perf_counter() - started) * 1000
        results.append(record)
        print(json.dumps({
            "event": "case_complete",
            "case": sample_index,
            "case_count": len(samples),
            "sample_id": sample.sample_id,
            "failed": bool(record.get("comparison_error")),
            "elapsed_ms": round(record["wall_clock_ms_including_wrapper"], 1),
        }), flush=True)
    return results


def _summarize(records: list[dict[str, Any]]) -> dict[str, Any]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for record in records:
        groups.setdefault(record["source_kind"], []).append(record)
    summaries = {}
    for source_kind, group in groups.items():
        arms = {}
        for name in ARM_NAMES:
            arm_records = [{
                "arm": record.get(name, {}),
                "ground_truth_text": record.get("ground_truth_text"),
                "ground_truth_fields": record.get("ground_truth_fields", {}),
            } for record in group]
            arms[name] = evaluate_arm(arm_records)
        summaries[source_kind] = {
            "cases": len(group),
            "metrics_by_arm": arms,
            "interpretation": (
                "Existing project-generated smoke-test image; a deterministic synthetic fixture, not a scanned invoice."
                if source_kind == "existing_project_synthetic_fixture" else
                "Controlled synthetic degradation cases sharing one rendered template; descriptive software checks, not independent real-world documents."
                if source_kind == "controlled_synthetic_degradation" else
                "Authorized SROIE annotated inputs; report only fields present in official annotations and disclose denominators."
            ),
        }
    return summaries


def _peak_rss_mb() -> float:
    # Linux ru_maxrss is KiB. This is whole-process peak RSS, including model
    # initialization, and is not an incremental per-image allocation measure.
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return round(float(value) / 1024.0, 2)


def _warm_recognizer(service: InvoiceOCRService, sample: OCRBenchmarkSample) -> dict[str, Any]:
    """Load model weights and exercise both input paths outside timed cases."""
    started = time.perf_counter()
    baseline_image = preprocess_image(sample.image.copy())
    service.recognize_page(baseline_image, page_number=1)
    adaptive_image = adaptive_preprocess_image(sample.image.copy()).processed_image
    service.recognize_page(adaptive_image, page_number=1)
    return {
        "warmup_recognition_calls": 2,
        "elapsed_ms": (time.perf_counter() - started) * 1000,
        "excluded_from_case_latency": True,
        "note": "Includes first-use model initialization/download when not cached; both baseline and adaptive image paths are warmed.",
    }


def _serializable(value: Any) -> Any:
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        return float(value)
    if isinstance(value, np.ndarray):
        return value.tolist()
    return str(value)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=("fixture", "synthetic", "both", "sroie"), default="both")
    parser.add_argument("--data-root", type=Path, help="Authorized, locally acquired SROIE extraction directory; no downloads are performed")
    parser.add_argument("--split", default="trainval", help="SROIE split containing images/, box/, and entities/ (default: trainval)")
    parser.add_argument("--limit", type=int, default=None, help="Maximum SROIE samples; deterministic filename order")
    parser.add_argument("--output", type=Path, default=Path("backend/experiments/results/phase9d_ocr"))
    args = parser.parse_args(argv)

    if args.source == "sroie" and args.data_root is None:
        parser.error("--data-root is required for --source sroie; the script never downloads data")
    samples: list[OCRBenchmarkSample] = []
    if args.source in {"fixture", "both"}:
        samples.append(existing_project_fixture_sample())
    if args.source in {"synthetic", "both"}:
        samples.extend(synthetic_degradation_samples())
    if args.source == "sroie":
        samples.extend(load_sroie_samples(args.data_root, args.split, args.limit))
    if not samples:
        parser.error("No benchmark samples selected")

    # One instance is shared across every matched arm and every sample. The
    # default pretrained OCR engine is the same production InvoiceOCRService.
    service = InvoiceOCRService(lang="en")
    warmup = _warm_recognizer(service, samples[0])
    print(json.dumps({"event": "recognizer_warmup_complete", **warmup}, indent=2), flush=True)
    records = _run_samples(samples, service)
    args.output.mkdir(parents=True, exist_ok=True)
    report = {
        "experiment_id": "phase9d_adaptive_ocr_field_extraction",
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "status": "completed_with_case_failures" if any(record.get("comparison_error") for record in records) else "completed",
        "data_policy": "No network acquisition; only locally supplied authorized annotations or labelled deterministic synthetic fixtures.",
        "source_selection": args.source,
        "sroie_split": args.split if args.source == "sroie" else None,
        "sample_count": len(records),
        "source_groups": _summarize(records),
        "recognizer": {
            "name": "project InvoiceOCRService / PaddleOCR pretrained English OCR",
            "same_instance_for_all_arms": True,
            "paddleocr_version": _package_version("paddleocr"),
            "paddlepaddle_version": _package_version("paddlepaddle"),
            "new_recognition_model_trained": False,
        },
        "runtime": {
            "python": platform.python_version(),
            "numpy": np.__version__,
            "opencv": cv2.__version__,
            "platform": platform.platform(),
            "recognizer_warmup": warmup,
            "whole_process_peak_rss_mb_including_model": _peak_rss_mb(),
            "peak_rss_note": "Process-level high-water mark; not incremental or per-image memory.",
        },
        "method": {
            "arms": list(ARM_NAMES),
            "baseline": "unchanged production preprocess_image + unchanged production extract_invoice",
            "preprocessing_isolation": "The baseline and adaptive preprocessing arms call the same InvoiceOCRService instance, model, language, and page API.",
            "extraction_isolation": "Adaptive OCR text is reused for both the production extractor and experimental candidate ranker.",
            "adaptive_thresholds": "Configured in AdaptiveConfig/QualityThresholds; heuristics require domain validation and are not universal cutoffs.",
            "perspective_correction": "Disabled because this experiment does not implement a validated high-confidence document-boundary detector; no uncertain warp is applied.",
        },
        "cases": records,
        "limitations": [
            "The existing-project and degradation cases are generated with OpenCV and are not independent scanned business documents.",
            "Results on synthetic cases must not be interpreted as real receipt/invoice accuracy or as statistical generalization.",
            "SROIE contains company/date/address/total labels, not invoice number, subtotal, tax components, or currency; do not score absent fields.",
            "Any SROIE report is valid only for the locally authorized annotated split and exact saved manifest; the official test split may not include public labels.",
            "Ranking scores are not calibrated probabilities; uncertain, low-score, close, or ambiguous fields require human review.",
        ],
    }
    output_file = args.output / "phase9d_ocr_benchmark.json"
    output_file.write_text(json.dumps(report, indent=2, ensure_ascii=False, default=_serializable) + "\n", encoding="utf-8")
    print(json.dumps({"status": report["status"], "sample_count": len(records), "source_groups": {key: value["cases"] for key, value in report["source_groups"].items()}, "output": str(output_file), "peak_rss_mb": report["runtime"]["whole_process_peak_rss_mb_including_model"]}, indent=2))
    return 0 if report["status"] == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
