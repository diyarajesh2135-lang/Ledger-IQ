import os

import numpy as np
import pytest

from app.services.invoice_ocr_service import InvoiceOCRService


def test_real_paddleocr_invoice_smoke():
    if os.environ.get("RUN_REAL_OCR_TESTS") != "1":
        pytest.skip("Set RUN_REAL_OCR_TESTS=1 to run the pretrained PaddleOCR integration test")
    cv2 = pytest.importorskip("cv2")  # imported here so collection never fails without OpenCV

    image = np.full((600, 900, 3), 255, dtype=np.uint8)
    for index, text in enumerate((
        "ABC Technologies",
        "Invoice No: INV-28491",
        "Subtotal: 40000",
        "Grand Total: 47200",
    )):
        cv2.putText(image, text, (30, 80 + index * 100), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (0, 0, 0), 2)

    result = InvoiceOCRService().recognize_page(image)

    assert result.engine == "paddleocr"
    assert result.tokens
    assert "ABC Technologies" in result.text
    assert any("INV-28491" in token.text for token in result.tokens)
    assert all(token.bounding_box for token in result.tokens)
    assert all(0 <= token.confidence <= 1 for token in result.tokens)
