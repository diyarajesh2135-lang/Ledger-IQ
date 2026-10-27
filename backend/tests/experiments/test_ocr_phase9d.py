from __future__ import annotations

from io import BytesIO
import json
import shutil

import cv2
import numpy as np
import pytest

from app.models.invoice_schemas import OCRResult, OCRToken
from experiments.ocr_phase9d.adaptive import adaptive_preprocess_image
from experiments.ocr_phase9d.baseline import compare_image_arms
from experiments.ocr_phase9d.dataset import (
    existing_project_fixture_sample,
    load_sroie_samples,
    synthetic_degradation_samples,
)
from experiments.ocr_phase9d.document import adaptive_preprocess_document
from experiments.ocr_phase9d.field_extraction import extract_invoice_fields
from experiments.ocr_phase9d.metrics import character_error_counts, evaluate_arm, word_error_counts
from experiments.ocr_phase9d.quality import analyze_image_quality


def _ocr_result(lines, confidence=0.95):
    tokens = []
    for index, text in enumerate(lines):
        y = index * 80 + 10
        tokens.append(OCRToken(
            text=text,
            confidence=confidence,
            bounding_box=[[20, y], [650, y], [650, y + 30], [20, y + 30]],
            page_number=1,
        ))
    return OCRResult(text="\n".join(lines), tokens=tokens, page_number=1, engine="test-double")


def _complete_ocr_result():
    return _ocr_result([
        "ACME FINANCE LIMITED",
        "INVOICE NO: INV-2026-041",
        "INVOICE DATE: 14/10/2026",
        "SUBTOTAL: INR 1,250.50",
        "CGST: INR 112.55",
        "SGST: INR 112.55",
        "GRAND TOTAL: INR 1,475.60",
    ])


def test_existing_project_fixture_is_unchanged_and_clean_page_is_not_overprocessed():
    sample = existing_project_fixture_sample()
    before = sample.image.copy()
    result = adaptive_preprocess_image(sample.image)
    assert np.array_equal(sample.image, before)
    assert np.array_equal(result.original_image, before)
    assert result.original_image is not sample.image
    assert result.operations == ["convert_to_grayscale"]
    assert result.processed_image.ndim == 2
    assert not result.fallback_used


def test_quality_features_report_pixel_resolution_not_invented_dpi():
    image = existing_project_fixture_sample().image
    quality = analyze_image_quality(image)
    assert quality["short_side_px"] == 600
    assert quality["effective_resolution_proxy_short_side_px"] == 600
    assert quality["dpi"] is None
    assert quality["laplacian_variance_blur_indicator"] > 0
    assert quality["contrast_std_0_255"] > 0
    assert 0 <= quality["skew_confidence_heuristic"] <= 1


def test_adaptive_operations_are_triggered_by_distinct_quality_signals():
    cases = {sample.sample_id: sample for sample in synthetic_degradation_samples()}
    outputs = {key: adaptive_preprocess_image(sample.image) for key, sample in cases.items()}
    assert any("mild_unsharp_mask" in op for op in outputs["blurred_synthetic"].operations)
    assert any("clahe_low_contrast" in op for op in outputs["low_contrast_synthetic"].operations)
    assert any("adaptive_threshold" in op for op in outputs["low_contrast_synthetic"].operations)
    assert any("deskew_" in op for op in outputs["skewed_3deg_synthetic"].operations)
    assert abs(outputs["skewed_3deg_synthetic"].quality_after["skew_angle_deg"]) < 0.5
    assert any("clahe_uneven_illumination" in op for op in outputs["uneven_illumination_synthetic"].operations)
    assert any("upscale_low_resolution" in op for op in outputs["low_resolution_synthetic"].operations)
    assert any("mild_nlmeans_denoise" in op for op in outputs["noise_synthetic"].operations)
    assert not any("adaptive_threshold" in op for op in outputs["faint_decimal_synthetic"].operations)
    assert all(not result.fallback_used for result in outputs.values())
    # No non-grayscale transform is unconditional across all cases.
    transform_sets = [set(result.operations) for result in outputs.values()]
    assert len(set(tuple(sorted(items - {"convert_to_grayscale"})) for items in transform_sets)) > 1


def test_perspective_warp_is_not_applied_without_a_boundary_detector():
    result = adaptive_preprocess_image(synthetic_degradation_samples()[0].image)
    assert result.config["perspective_correction_enabled"] is False
    assert not any("perspective" in operation for operation in result.operations)


def test_processing_failure_falls_back_to_exact_original(monkeypatch):
    sample = next(item for item in synthetic_degradation_samples() if item.sample_id == "noise_synthetic")
    original = sample.image.copy()
    def fail(*args, **kwargs):
        raise RuntimeError("forced test failure")
    monkeypatch.setattr("experiments.ocr_phase9d.adaptive.cv2.fastNlMeansDenoising", fail)
    result = adaptive_preprocess_image(sample.image)
    assert result.fallback_used
    assert "forced test failure" in result.fallback_reason
    assert np.array_equal(result.original_image, original)
    assert np.array_equal(result.processed_image, original)
    assert np.array_equal(sample.image, original)


def test_scored_extraction_ranks_invoice_fields_and_uses_arithmetic_only_as_support():
    result = extract_invoice_fields([_complete_ocr_result()])
    expected = {
        "vendor": "ACME FINANCE LIMITED",
        "invoice_number": "INV-2026-041",
        "invoice_date": "2026-10-14",
        "subtotal": "1250.50",
        "cgst": "112.55",
        "sgst": "112.55",
        "total_amount": "1475.60",
        "currency": "INR",
    }
    for field, value in expected.items():
        assert result["fields"][field]["value"] == value
        assert result["fields"][field]["status"] == "RANKED_CANDIDATE"
        assert sum(result["fields"][field]["feature_contributions"].values()) == pytest.approx(result["fields"][field]["score"], abs=.0001)
    assert result["fields"]["currency"]["candidates"][0]["evidence_count"] == 4
    assert result["arithmetic_validation"]["checked"] is True
    assert result["arithmetic_validation"]["passes"] is True
    assert result["arithmetic_validation"]["tolerance"] == "0.02"
    assert result["arithmetic_validation"]["support_only"] is True
    assert result["fields"]["igst"]["needs_human_review"] is True


def test_ambiguous_date_and_currency_are_escalated_for_human_review():
    result = extract_invoice_fields([_ocr_result(["ALPHA STORES", "DATE: 01/02/2026", "TOTAL: $25.00"])])
    assert result["fields"]["invoice_date"]["value"] is not None
    assert result["fields"]["invoice_date"]["needs_human_review"] is True
    assert "ambiguous_value_format" in result["fields"]["invoice_date"]["review_reasons"]
    assert result["fields"]["currency"]["value"] == "USD"
    assert result["fields"]["currency"]["needs_human_review"] is True
    assert "ambiguous_value_format" in result["fields"]["currency"]["review_reasons"]


def test_close_conflicting_invoice_number_candidates_require_review():
    result = extract_invoice_fields([_ocr_result(["ACME", "INVOICE NO: AB-100", "INVOICE NO: AB-101"])])
    field = result["fields"]["invoice_number"]
    assert len(field["candidates"]) == 2
    assert field["needs_human_review"] is True
    assert "ambiguous_candidate_margin" in field["review_reasons"]


def test_missing_and_low_confidence_fields_do_not_get_silently_accepted():
    missing = extract_invoice_fields([OCRResult(text="", tokens=[], page_number=1, engine="test-double")])
    assert missing["fields"]["total_amount"]["status"] == "MISSING_REVIEW"
    low = extract_invoice_fields([_ocr_result(["ACME", "TOTAL: 12.00"], confidence=.15)])
    assert low["fields"]["total_amount"]["needs_human_review"] is True


def test_edit_metrics_use_character_and_word_token_distance():
    assert character_error_counts("AB 12", "AB 13") == (1, 5)
    assert word_error_counts("foo bar", "foo baz") == (1, 2)
    assert word_error_counts("one two three", "one three") == (1, 3)


def test_field_metrics_separate_top_candidate_accuracy_from_accepted_accuracy():
    summary = evaluate_arm([{
        "ground_truth_text": "Invoice Total 12.00",
        "ground_truth_fields": {"total_amount": "12"},
        "arm": {
            "recognized_text": "Invoice Total 12.00",
            "fields": {"total_amount": {"value": "12.00", "needs_human_review": True}},
            "latency_ms": 12.0,
            "failed": False,
        },
    }], fields=["total_amount"])
    assert summary["character_error_rate_micro"] == 0
    assert summary["word_error_rate_micro"] == 0
    assert summary["per_field"]["total_amount"]["candidate_exact_match_accuracy"] == 1
    assert summary["per_field"]["total_amount"]["accepted_exact_match_accuracy"] is None
    assert summary["field_review_rate_micro"] == 1
    assert summary["mean_latency_ms"] == 12


def test_sroie_adapter_reads_only_paired_local_annotations(tmp_path):
    split = tmp_path / "trainval"
    for name in ("images", "box", "entities"):
        (split / name).mkdir(parents=True)
    image = np.full((40, 80, 3), 255, dtype=np.uint8)
    ok, encoded = cv2.imencode(".jpg", image)
    assert ok
    (split / "images" / "receipt1.jpg").write_bytes(encoded.tobytes())
    (split / "box" / "receipt1.txt").write_text("0,0,10,0,10,10,0,10,STARBUCKS\n", encoding="utf-8")
    (split / "entities" / "receipt1.txt").write_text(json.dumps({"company": "STARBUCKS", "date": "14/03/2015", "address": "Main St", "total": "4.95"}), encoding="utf-8")
    samples = load_sroie_samples(tmp_path, "trainval")
    assert len(samples) == 1
    assert samples[0].ground_truth_text == "STARBUCKS"
    assert samples[0].ground_truth_fields["vendor"] == "STARBUCKS"
    assert samples[0].ground_truth_fields["invoice_date"] == "14/03/2015"
    assert samples[0].ground_truth_fields["total_amount"] == "4.95"
    assert samples[0].source_kind == "sroie_authorized_annotated"
    assert "cgst" not in samples[0].ground_truth_fields


def test_sroie_loader_fails_closed_without_local_data(tmp_path):
    with pytest.raises(FileNotFoundError, match="images"):
        load_sroie_samples(tmp_path)


def test_sroie_loader_rejects_missing_paired_annotations(tmp_path):
    split = tmp_path / "trainval"
    for name in ("images", "box", "entities"):
        (split / name).mkdir(parents=True)
    image = np.full((40, 80, 3), 255, dtype=np.uint8)
    ok, encoded = cv2.imencode(".jpg", image)
    assert ok
    (split / "images" / "unpaired.jpg").write_bytes(encoded.tobytes())
    with pytest.raises(ValueError, match="lacked paired OCR/entity annotations"):
        load_sroie_samples(tmp_path, "trainval")


def test_synthetic_degradation_generation_is_deterministic():
    first = synthetic_degradation_samples(seed=42)
    second = synthetic_degradation_samples(seed=42)
    assert [sample.sample_id for sample in first] == [sample.sample_id for sample in second]
    assert all(np.array_equal(a.image, b.image) for a, b in zip(first, second))


def test_matched_comparison_uses_one_recognizer_for_both_preprocessing_arms():
    ocr = _complete_ocr_result()
    class CountingService:
        def __init__(self):
            self.calls = []
        def recognize_page(self, image, page_number=1):
            self.calls.append((image.copy(), page_number))
            return ocr
    service = CountingService()
    image = existing_project_fixture_sample().image
    untouched = image.copy()
    result = compare_image_arms(image, "test-invoice", ocr_service=service)
    assert result["same_ocr_service_instance_for_all_arms"] is True
    assert len(service.calls) == 2
    assert len(result["arms"]) == 3
    assert result["adaptive_preprocessing"]["original_preserved"] is True
    assert np.array_equal(image, untouched)
    assert result["arms"]["adaptive_preprocess_plus_experimental_field_ranker"]["fields"]["total_amount"]["value"] == "1475.60"


def test_adaptive_pdf_document_wrapper_preserves_all_page_order():
    if shutil.which("pdftoppm") is None:
        pytest.skip("Poppler is required to render PDF fixtures")
    from reportlab.pdfgen import canvas
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(360, 240))
    pdf.drawString(30, 180, "Invoice Page One")
    pdf.showPage()
    pdf.drawString(30, 180, "Invoice Page Two")
    pdf.showPage()
    pdf.save()
    content = buffer.getvalue()
    results = adaptive_preprocess_document(content, ".pdf", pdf_dpi=72)
    assert len(results) == 2
    assert all(result.original_image.size > 0 for result in results)
    assert all(result.processed_image.ndim == 2 for result in results)


def test_adaptive_document_rejects_invalid_content_and_extension():
    with pytest.raises(ValueError):
        adaptive_preprocess_document(b"", ".png")
    with pytest.raises(ValueError, match="Unsupported"):
        adaptive_preprocess_document(b"data", ".docx")
