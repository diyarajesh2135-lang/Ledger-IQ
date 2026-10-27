import cv2
import numpy as np
import pytest

from app.models.invoice_schemas import InvoiceData, OCRResult, OCRToken
from app.services.invoice_duplicate_service import detect_duplicate, perceptual_hash_similarity
from app.services.invoice_extraction_service import extract_invoice
from app.services.invoice_ocr_service import InvoiceOCRService
from app.services.invoice_preprocessing_service import InvoicePreprocessingError, preprocess_document, preprocess_image
from app.services.invoice_reconciliation_service import reconcile_invoice
from app.services.invoice_transaction_service import invoice_to_transaction
from app.services.invoice_validation_service import validate_invoice


def _image_bytes():
    image = np.full((100, 200, 3), 255, dtype=np.uint8)
    cv2.putText(image, "INVOICE", (10, 50), cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 0, 0), 2)
    return cv2.imencode(".png", image)[1].tobytes()


def _invoice(**overrides):
    values = dict(invoice_id="inv-1", vendor="ABC Technologies", invoice_number="INV-28491", invoice_date="2026-09-12", subtotal=40000, cgst=3600, sgst=3600, total_tax=7200, total_amount=47200, raw_text="ABC Technologies INV-28491")
    values.update(overrides)
    return InvoiceData(**values)


def test_image_preprocessing_pipeline_and_invalid_input():
    processed = preprocess_document(_image_bytes(), ".png")
    assert len(processed) == 1
    assert len(processed[0].shape) == 2
    assert set(np.unique(processed[0])).issubset({0, 255})
    with pytest.raises(InvoicePreprocessingError): preprocess_document(b"bad", ".png")


def test_preprocessing_stage_returns_grayscale_thresholded_image():
    image = cv2.imdecode(np.frombuffer(_image_bytes(), np.uint8), cv2.IMREAD_COLOR)
    output = preprocess_image(image)
    assert output.shape == image.shape[:2]


class MockOCREngine:
    def ocr(self, image, cls=True):
        box = [[0, 0], [100, 0], [100, 20], [0, 20]]
        return [[[box, ("ABC Technologies", 0.98)]]]


def test_mocked_ocr_preserves_text_boxes_and_confidence():
    result = InvoiceOCRService(engine=MockOCREngine()).recognize_page(np.zeros((10, 10), dtype=np.uint8))
    assert result.text == "ABC Technologies"
    assert result.tokens[0].confidence == 0.98
    assert result.tokens[0].bounding_box is not None
    assert result.engine == "paddleocr"


def test_ocr_service_reports_missing_paddleocr_explicitly(monkeypatch):
    service = InvoiceOCRService()
    monkeypatch.setitem(__import__("sys").modules, "paddleocr", None)
    with pytest.raises(RuntimeError):
        _ = service.engine


def test_extraction_parses_invoice_fields_and_gst_values():
    ocr = [OCRResult(text="ABC Technologies\nInvoice No: INV-28491\nInvoice Date: 12/09/2026\nGSTIN: 27ABCDE1234F1Z5\nSubtotal: ₹40,000\nCGST: ₹3,600\nSGST: ₹3,600\nGrand Total: ₹47,200")]
    invoice = extract_invoice(ocr, "inv-1")
    assert invoice.vendor == "ABC Technologies"
    assert invoice.invoice_number == "INV-28491"
    assert invoice.invoice_date.isoformat() == "2026-09-12"
    assert invoice.gstin == "27ABCDE1234F1Z5"
    assert invoice.total_amount == 47200
    assert invoice.total_tax == 7200
    assert invoice.field_confidence["total_amount"].confidence > 0


def test_validation_passes_correct_totals_and_rejects_bad_totals():
    assert validate_invoice(_invoice()).status.value == "PASS"
    invalid = validate_invoice(_invoice(total_amount=50000))
    assert invalid.status.value == "ERROR"
    assert any("differs" in issue.message for issue in invalid.issues)


def test_validation_detects_negative_values_future_date_and_missing_fields():
    result = validate_invoice(_invoice(subtotal=-1, invoice_date="2099-01-01", vendor=None))
    assert result.status.value == "ERROR"
    assert any("negative" in issue.message for issue in result.issues)
    assert any("future" in issue.message for issue in result.issues)
    assert any("Missing critical" in issue.message for issue in result.issues)


def test_invoice_transaction_mapping_preserves_source_and_reference():
    transaction = invoice_to_transaction(_invoice(), row_id=7)
    assert transaction.row_id == 7
    assert transaction.amount == -47200
    assert transaction.source == "invoice_ocr"
    assert transaction.invoice_id == "inv-1"
    assert transaction.reference_number == "INV-28491"


def test_invoice_transaction_requires_total():
    with pytest.raises(ValueError): invoice_to_transaction(_invoice(total_amount=None))


def test_reconciliation_exact_match_and_vendor_variation():
    result = reconcile_invoice(_invoice(), [{"amount": -47200, "vendor": "ABC Technologies Ltd", "transaction_date": "2026-09-15", "transaction_type": "debit"}])
    assert result.status == "POSSIBLE_MATCH"
    assert result.match_score > 0.8
    assert {signal.name for signal in result.signals} == {"amount", "vendor", "date", "reference", "currency", "transaction_type"}
    assert "PAYMENT_STATUS_UNKNOWN" in result.mismatch_reasons
    assert "BANK_EVIDENCE_UNKNOWN" in result.mismatch_reasons
    assert "LEDGER_EVIDENCE_UNKNOWN" in result.mismatch_reasons


def test_reconciliation_amount_mismatch_and_no_match():
    mismatch = reconcile_invoice(_invoice(), [{"amount": -1000, "vendor": "Other", "transaction_date": "2020-01-01"}])
    assert mismatch.status == "MISMATCH"
    assert mismatch.matched_transaction is None
    assert reconcile_invoice(_invoice(), []).status == "NO_MATCH"


def test_duplicate_detection_exact_and_near_duplicate():
    duplicate = detect_duplicate(_invoice(), [_invoice(invoice_id="inv-2")])
    assert duplicate.status == "POSSIBLE_DUPLICATE"
    assert duplicate.duplicate_score > 0.9
    near = detect_duplicate(_invoice(), [_invoice(invoice_id="inv-3", vendor="ABC Tech", invoice_number="OTHER", total_amount=47210)], ocr_similarity=0.9)
    assert near.status in {"POSSIBLE_DUPLICATE", "REQUIRES_REVIEW"}


def test_duplicate_detection_different_invoice():
    result = detect_duplicate(_invoice(), [_invoice(invoice_id="inv-4", vendor="Different", invoice_number="DIFF", total_amount=1)])
    assert result.status == "NOT_DUPLICATE"


def test_perceptual_hash_similarity_for_identical_images():
    image = _image_bytes()
    assert perceptual_hash_similarity(image, image) == 1.0


def test_deskew_leaves_upright_pages_alone_and_straightens_rotated_ones():
    """Regression: with OpenCV >= 4.5 an upright page used to measure ~90 degrees and was rotated off the canvas."""
    from app.services.invoice_preprocessing_service import correct_skew, skew_angle, threshold_image
    page = np.full((500, 900), 255, dtype=np.uint8)
    for i, text in enumerate(["Shree Vinayak Traders", "Invoice No: SV-7781", "Grand Total: 11,800.00"]):
        cv2.putText(page, text, (40, 100 + 80 * i), cv2.FONT_HERSHEY_SIMPLEX, 1.3, 0, 2)
    binary = threshold_image(page)
    assert np.array_equal(correct_skew(binary), binary)
    for degrees in (4, -6, 10):
        rotated = cv2.warpAffine(binary, cv2.getRotationMatrix2D((450, 250), degrees, 1.0), (900, 500), borderValue=255)
        assert abs(skew_angle(rotated)) > 3
        assert abs(skew_angle(correct_skew(rotated))) < 1


def test_adaptive_preprocessing_is_selectable_and_leaves_the_input_untouched():
    from app.services.invoice_preprocessing_service import InvoicePreprocessingError
    content = _image_bytes()
    baseline = preprocess_document(content, ".png", mode="baseline")
    adaptive = preprocess_document(content, ".png", mode="adaptive")
    assert len(baseline) == len(adaptive) == 1
    assert adaptive[0].size > 0 and adaptive[0].ndim in (2, 3)
    # Quality-triggered: a clean, high-contrast image is not binarised the way the baseline always is.
    assert not np.array_equal(adaptive[0], baseline[0])
    with pytest.raises(InvoicePreprocessingError):
        preprocess_document(content, ".png", mode="magic")


def test_preprocessing_mode_comes_from_settings(monkeypatch):
    from app.config import get_settings
    from app.services import invoice_preprocessing_service as P
    calls = []
    monkeypatch.setattr(P, "adaptive_preprocess", lambda image: calls.append("adaptive") or image)
    monkeypatch.setattr(get_settings(), "OCR_PREPROCESSING", "adaptive")
    P.preprocess_document(_image_bytes(), ".png")
    assert calls == ["adaptive"]
