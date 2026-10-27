"""Opt-in end-to-end test with the real PaddleOCR model (no mocks): a synthetic invoice image is
uploaded through the API, read by OCR, extracted, scored, validated and re-uploaded as a duplicate.

    RUN_REAL_OCR_TESTS=1 python -m pytest tests/test_invoice_real_ocr_e2e.py   (needs requirements-ocr.txt)

The image is rendered with an OpenCV font: clean and synthetic, so passing shows the pipeline
works end to end, not how accurate OCR is on real scanned invoices.
"""
import os

import pytest
from fastapi.testclient import TestClient

from helpers import auth_headers

LINES = ["Shree Vinayak Traders", "Invoice No: SV-7781", "Invoice Date: 05/04/2025",
         "Taxable Value: 10,000.00", "CGST: 900.00", "SGST: 900.00", "Grand Total: 11,800.00"]


def _image() -> bytes:
    cv2 = pytest.importorskip("cv2")
    import numpy as np
    image = np.full((80 + 70 * len(LINES), 1100, 3), 255, dtype=np.uint8)
    for i, line in enumerate(LINES):
        cv2.putText(image, line, (40, 80 + 70 * i), cv2.FONT_HERSHEY_SIMPLEX, 1.3, (0, 0, 0), 2)
    return cv2.imencode(".png", image)[1].tobytes()


def test_real_ocr_invoice_upload_extract_validate_and_duplicate(settings):
    if os.environ.get("RUN_REAL_OCR_TESTS") != "1":
        pytest.skip("Set RUN_REAL_OCR_TESTS=1 to run the real PaddleOCR end-to-end invoice test")
    import importlib.util
    if importlib.util.find_spec("paddleocr") is None:  # checked without importing: the OCR service must import it first
        pytest.skip("PaddleOCR is not installed (backend/requirements-ocr.txt)")
    from app.main import app
    client = TestClient(app, headers=auth_headers(settings, organization_id="org-real-ocr"))
    png = _image()
    up = client.post("/api/v1/invoices/upload", files={"file": ("scan.png", png, "image/png")})
    assert up.status_code == 201, up.text
    assert up.json()["text_source"] == "paddleocr"
    detail = client.get(f"/api/v1/invoices/{up.json()['invoice_id']}").json()
    extracted = detail["extracted"]
    assert detail["ocr"]["tokens"] and all(0 <= t["confidence"] <= 1 for t in detail["ocr"]["tokens"])
    assert extracted["invoice_number"] == "SV-7781"
    assert extracted["total_amount"] == 11800.0
    reasons = extracted["field_confidence"]["invoice_number"]["reasons"]
    assert any("OCR recognition confidence" in r for r in reasons)
    assert client.post("/api/v1/invoices/upload", files={"file": ("again.png", png, "image/png")}).json()["duplicate"]["status"] == "EXACT_DUPLICATE"
