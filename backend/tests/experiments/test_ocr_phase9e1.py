from __future__ import annotations

import csv
from decimal import Decimal
import json
import shutil

import cv2
import numpy as np
import pytest

from app.models.invoice_schemas import OCRResult, OCRToken
from experiments.ocr_phase9d.adaptive import AdaptiveConfig
from experiments.ocr_phase9d.field_extraction import FieldExtractionConfig
from experiments.ocr_phase9d.quality import QualityThresholds
from experiments.ocr_phase9e1.local_dataset import (
    REQUIRED_COLUMNS,
    validate_local_dataset,
    write_private_manifest,
)
from experiments.ocr_phase9e1.runner import (
    ARM_ADAPTIVE,
    ARM_BASELINE,
    ARM_RANKER,
    _bootstrap_mean_ci,
    load_frozen_settings,
    run_local_benchmark,
)
from experiments.ocr_phase9e1.run_benchmark import main as run_benchmark_main


HEADER = [
    "document_id", "file", "document_origin", "document_type", "split", "reference_text",
    "invoice_number", "date", "subtotal", "tax", "total",
]
LINES = [
    "ACME STORE",
    "INVOICE NO: INV-123",
    "DATE: 2026-09-12",
    "SUBTOTAL: 10.00",
    "CGST: 1.00",
    "GRAND TOTAL: 11.00",
]


def _write_png(path, *, blank=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    image = np.full((380, 600, 3), 255, dtype=np.uint8)
    if not blank:
        for index, line in enumerate(LINES):
            cv2.putText(image, line, (20, 50 + index * 50), cv2.FONT_HERSHEY_SIMPLEX, .7, (0, 0, 0), 1, cv2.LINE_AA)
    ok, encoded = cv2.imencode(".png", image)
    assert ok
    path.write_bytes(encoded.tobytes())
    return image


def _row(document_id="private-id-987", file="scan.png", **overrides):
    row = {
        "document_id": document_id,
        "file": file,
        "document_origin": "fixture",
        "document_type": "invoice",
        "split": "final",
        "reference_text": "\n".join(LINES),
        "invoice_number": "INV-123",
        "date": "2026-09-12",
        "subtotal": "10.00",
        "tax": "1.00",
        "total": "11.00",
    }
    row.update(overrides)
    return row


def _write_csv(path, rows, header=HEADER):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=header)
        writer.writeheader()
        writer.writerows(rows)
    return path


def _ocr_result(page_number=1, lines=LINES):
    tokens = []
    for index, line in enumerate(lines):
        y = index * 45 + 10
        tokens.append(OCRToken(
            text=line,
            confidence=.98,
            bounding_box=[[15, y], [540, y], [540, y + 25], [15, y + 25]],
            page_number=page_number,
        ))
    return OCRResult(text="\n".join(lines), tokens=tokens, page_number=page_number, engine="fixture-double")


class FakeOCRService:
    def __init__(self, *, fail=False, fail_page=None):
        self.calls = []
        self.fail = fail
        self.fail_page = fail_page

    def recognize_page(self, image, page_number=1):
        self.calls.append(page_number)
        if self.fail or self.fail_page == page_number:
            raise RuntimeError("private test exception should not be serialized")
        lines = [f"PAGE {page_number}"] if len(self.calls) and image.shape[0] < 100 else LINES
        return _ocr_result(page_number, lines)


def _fixture_dataset(tmp_path, rows=None):
    root = tmp_path / "local docs"
    root.mkdir()
    _write_png(root / "scan.png")
    annotations = _write_csv(tmp_path / "annotations.csv", rows or [_row()])
    validation = validate_local_dataset(root, annotations, "final")
    assert validation.valid, validation.errors
    return root, annotations, validation


def test_frozen_config_matches_phase9d_defaults():
    payload, adaptive, field_config, digest = load_frozen_settings()
    assert payload["protocol_version"] == "phase9e1-frozen-v1"
    assert adaptive == AdaptiveConfig(quality=QualityThresholds())
    assert field_config == FieldExtractionConfig()
    assert len(digest) == 64


def test_local_import_accepts_unavailable_fields_and_preserves_reference_text(tmp_path):
    root = tmp_path / "docs"
    root.mkdir()
    _write_png(root / "receipt.png")
    annotations = _write_csv(tmp_path / "annotations.csv", [
        _row(document_id="receipt-1", file="receipt.png", document_type="receipt", invoice_number="", date="", subtotal="", tax="", total="12.30")
    ])
    validation = validate_local_dataset(root, annotations, "final")
    assert validation.valid
    document = validation.documents[0]
    assert document.document_type == "receipt"
    assert document.ground_truth_fields == {
        "invoice_number": None,
        "invoice_date": None,
        "subtotal": None,
        "total_tax": None,
        "total_amount": "12.30",
    }
    assert document.reference_text == "\n".join(LINES)


def test_required_annotation_columns_are_checked(tmp_path):
    root = tmp_path / "docs"
    root.mkdir()
    annotations = _write_csv(tmp_path / "annotations.csv", [], header=["document_id", "file"])
    validation = validate_local_dataset(root, annotations)
    assert not validation.valid
    assert "missing required CSV columns" in validation.errors[0]
    assert "reference_text" in validation.errors[0]


def test_document_origin_must_be_explicit(tmp_path):
    root = tmp_path / "docs"
    root.mkdir()
    _write_png(root / "scan.png")
    row = _row()
    row.pop("document_origin")
    annotations = _write_csv(tmp_path / "annotations.csv", [row])
    validation = validate_local_dataset(root, annotations)
    assert not validation.valid
    assert any("document_origin must be explicitly set" in error for error in validation.errors)


def test_duplicate_document_ids_and_duplicate_file_references_are_rejected(tmp_path):
    root = tmp_path / "docs"
    root.mkdir()
    _write_png(root / "a.png")
    _write_png(root / "b.png")
    annotations = _write_csv(tmp_path / "annotations.csv", [
        _row(document_id="same", file="a.png"),
        _row(document_id="same", file="b.png"),
    ])
    validation = validate_local_dataset(root, annotations)
    assert not validation.valid
    assert any("duplicate document_id" in error for error in validation.errors)

    annotations = _write_csv(tmp_path / "same-file.csv", [
        _row(document_id="one", file="a.png"),
        _row(document_id="two", file="a.png"),
    ])
    validation = validate_local_dataset(root, annotations)
    assert not validation.valid
    assert any("same file is referenced" in error for error in validation.errors)


def test_missing_files_unsupported_extensions_and_path_traversal_are_rejected(tmp_path):
    root = tmp_path / "docs"
    root.mkdir()
    for file_name in ("missing.png", "scan.gif", "../outside.png"):
        annotations = _write_csv(tmp_path / "one.csv", [_row(file=file_name)])
        validation = validate_local_dataset(root, annotations)
        assert not validation.valid
        assert validation.errors


def test_invalid_money_and_ambiguous_or_invalid_dates_are_rejected(tmp_path):
    root = tmp_path / "docs"
    root.mkdir()
    _write_png(root / "scan.png")
    for values in ({"tax": "1.234"}, {"subtotal": "1.234,56"}, {"date": "01/02/2026"}, {"date": "2026-02-30"}, {"total": "NaN"}):
        annotations = _write_csv(tmp_path / "bad.csv", [_row(**values)])
        validation = validate_local_dataset(root, annotations)
        assert not validation.valid
        assert validation.errors


def test_split_selection_is_explicit_and_does_not_mix_development_and_final(tmp_path):
    root = tmp_path / "docs"
    root.mkdir()
    _write_png(root / "dev.png")
    _write_png(root / "final.png")
    annotations = _write_csv(tmp_path / "annotations.csv", [
        _row(document_id="dev", file="dev.png", split="development"),
        _row(document_id="final", file="final.png", split="final"),
    ])
    final = validate_local_dataset(root, annotations, "final")
    dev = validate_local_dataset(root, annotations, "development")
    assert final.valid and [d.document_id for d in final.documents] == ["final"]
    assert dev.valid and [d.document_id for d in dev.documents] == ["dev"]


def test_mixed_real_and_fixture_origins_are_rejected_from_one_comparison(tmp_path):
    root = tmp_path / "docs"
    root.mkdir()
    _write_png(root / "a.png")
    _write_png(root / "b.png")
    rows = [
        _row(document_id="a", file="a.png", document_origin="fixture"),
        _row(document_id="b", file="b.png", document_origin="real"),
    ]
    annotations = _write_csv(tmp_path / "annotations.csv", rows)
    validation = validate_local_dataset(root, annotations, "final")
    assert validation.valid
    with pytest.raises(ValueError, match="not a mixture"):
        run_local_benchmark(validation, split="final", service=FakeOCRService())


def test_fixture_rows_are_rejected_by_benchmark_cli_unless_explicitly_allowed(tmp_path):
    root = tmp_path / "docs"
    root.mkdir()
    _write_png(root / "scan.png")
    annotations = _write_csv(tmp_path / "annotations.csv", [_row()])
    with pytest.raises(SystemExit) as exc:
        run_benchmark_main([
            "--data-root", str(root),
            "--annotations", str(annotations),
            "--output", str(tmp_path / "results"),
        ])
    assert exc.value.code == 2


def test_import_manifest_is_private_and_rejects_project_path(tmp_path):
    root, _, validation = _fixture_dataset(tmp_path)
    private = write_private_manifest(validation, tmp_path / "private" / "manifest.json")
    payload = json.loads(private.read_text(encoding="utf-8"))
    assert payload["document_count"] == 1
    assert payload["records"][0]["document_id"] == "private-id-987"
    assert len(payload["records"][0]["sha256"]) == 64
    with pytest.raises(ValueError, match="outside the project"):
        write_private_manifest(validation, __file__)


def test_bootstrap_ci_is_deterministic_and_suppressed_below_n_five():
    small = _bootstrap_mean_ci([1.0, 2.0, 3.0, 4.0], seed=10)
    assert small["ci95_low"] is None
    assert small["method"] == "not_estimated_below_minimum_n"
    values = [0.0, 0.1, -0.2, 0.05, -0.1]
    first = _bootstrap_mean_ci(values, seed=42)
    second = _bootstrap_mean_ci(values, seed=42)
    assert first == second
    assert first["ci95_low"] <= first["ci95_high"]
    assert first["n_pairs"] == 5


def test_paired_benchmark_uses_same_service_and_emits_only_redacted_metrics(tmp_path):
    _, _, validation = _fixture_dataset(tmp_path)
    service = FakeOCRService()
    report, markdown = run_local_benchmark(validation, split="final", service=service)
    assert report["real_document_evaluation_performed"] is False
    assert report["data_kind"] == "fixture_workflow_test_only"
    assert report["document_count"] == 1
    assert report["recognizer"]["same_service_instance_all_documents_and_arms"] is True
    assert len(service.calls) == 4  # two synthetic warm-up calls and two matched arms
    row = report["documents"][0]
    assert row["document_key"] == "doc-0001"
    assert row["arms"][ARM_BASELINE]["failed"] is False
    assert row["arms"][ARM_ADAPTIVE]["failed"] is False
    assert row["arms"][ARM_RANKER]["failed"] is False
    assert report["summaries"]["overall"]["metrics_by_arm"][ARM_BASELINE]["total_extraction_accuracy"] == 1.0
    assert report["summaries"]["overall"]["paired_differences_vs_baseline"][ARM_ADAPTIVE]["cer"]["ci95_low"] is None
    assert report["summaries"]["by_document_type"]["invoice"]["metric_status"] == "suppressed_low_n"
    serialized = json.dumps(report, ensure_ascii=False)
    for secret in ("private-id-987", "scan.png", "ACME STORE", "INV-123", "10.00", "11.00"):
        assert secret not in serialized
    assert "private-id-987" not in markdown and "INV-123" not in markdown
    assert "No source paths" in markdown


def test_corrupt_document_is_retained_as_failed_case_and_counted(tmp_path):
    root = tmp_path / "docs"
    root.mkdir()
    (root / "broken.png").write_bytes(b"")
    annotations = _write_csv(tmp_path / "annotations.csv", [_row(document_id="broken", file="broken.png")])
    validation = validate_local_dataset(root, annotations, "final")
    assert validation.valid  # Existing corrupt documents are benchmark failures, not silently filtered.
    report, _ = run_local_benchmark(validation, split="final", service=FakeOCRService())
    assert report["document_count"] == 1
    assert report["status"] == "completed_with_document_failures"
    for arm in (ARM_BASELINE, ARM_ADAPTIVE, ARM_RANKER):
        assert report["summaries"]["overall"]["metrics_by_arm"][arm]["documents_evaluated"] == 1
        assert report["summaries"]["overall"]["metrics_by_arm"][arm]["failures"] == 1
        assert report["documents"][0]["arms"][arm]["failed"] is True


def test_recognition_failures_are_kept_without_serializing_exception_messages(tmp_path):
    _, _, validation = _fixture_dataset(tmp_path)
    report, _ = run_local_benchmark(validation, split="final", service=FakeOCRService(fail=True))
    assert report["document_count"] == 1
    assert report["status"] == "completed_with_document_failures"
    assert report["summaries"]["overall"]["metrics_by_arm"][ARM_BASELINE]["failure_rate"] == 1.0
    text = json.dumps(report)
    assert "RuntimeError" in text
    assert "private test exception should not be serialized" not in text


def test_ranker_only_failure_does_not_mark_adaptive_production_extractor_failed(tmp_path, monkeypatch):
    _, _, validation = _fixture_dataset(tmp_path)
    def fail_ranker(*args, **kwargs):
        raise RuntimeError("ranker failure")
    monkeypatch.setattr("experiments.ocr_phase9e1.runner.extract_invoice_fields", fail_ranker)
    report, _ = run_local_benchmark(validation, split="final", service=FakeOCRService())
    row = report["documents"][0]
    assert row["arms"][ARM_BASELINE]["failed"] is False
    assert row["arms"][ARM_ADAPTIVE]["failed"] is False
    assert row["arms"][ARM_RANKER]["failed"] is True


def test_symlink_that_escapes_data_root_is_rejected(tmp_path):
    root = tmp_path / "docs"
    root.mkdir()
    outside = tmp_path / "outside.png"
    _write_png(outside)
    link = root / "linked.png"
    try:
        link.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation is not supported")
    annotations = _write_csv(tmp_path / "annotations.csv", [_row(file="linked.png")])
    validation = validate_local_dataset(root, annotations)
    assert not validation.valid
    assert any("outside --data-root" in error for error in validation.errors)


def test_two_page_pdf_is_kept_in_page_order_for_both_arms(tmp_path):
    if shutil.which("pdftoppm") is None:
        pytest.skip("Poppler pdftoppm is required for local PDF rendering")
    reportlab = pytest.importorskip("reportlab.pdfgen.canvas")
    from io import BytesIO
    buffer = BytesIO()
    canvas = reportlab.Canvas(buffer, pagesize=(360, 240))
    canvas.drawString(20, 190, "Invoice page one")
    canvas.showPage()
    canvas.drawString(20, 190, "Invoice page two")
    canvas.showPage()
    canvas.save()
    root = tmp_path / "docs"
    root.mkdir()
    (root / "two-page.pdf").write_bytes(buffer.getvalue())
    annotations = _write_csv(tmp_path / "annotations.csv", [
        _row(document_id="two-page", file="two-page.pdf", reference_text="PAGE 1\nPAGE 2", invoice_number="", date="", subtotal="", tax="", total="")
    ])
    validation = validate_local_dataset(root, annotations, "final")
    assert validation.valid
    service = FakeOCRService()
    report, _ = run_local_benchmark(validation, split="final", service=service)
    row = report["documents"][0]
    assert row["arms"][ARM_BASELINE]["page_count"] == 2
    assert row["arms"][ARM_ADAPTIVE]["page_count"] == 2
    assert row["page_counts_aligned"] is True
    assert service.calls[-4:] == [1, 2, 1, 2]


def test_available_field_denominators_do_not_impute_blank_labels(tmp_path):
    root = tmp_path / "docs"
    root.mkdir()
    _write_png(root / "scan.png")
    annotations = _write_csv(tmp_path / "annotations.csv", [
        _row(invoice_number="", date="", subtotal="", tax="", total="11.00")
    ])
    validation = validate_local_dataset(root, annotations)
    assert validation.valid
    report, _ = run_local_benchmark(validation, split="final", service=FakeOCRService())
    stats = report["summaries"]["overall"]["metrics_by_arm"][ARM_BASELINE]
    assert stats["field_comparisons"] == 1
    assert stats["per_field"]["total_amount"]["documents_scored"] == 1
    assert stats["per_field"]["invoice_number"]["documents_scored"] == 0
