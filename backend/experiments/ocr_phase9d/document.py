"""Experimental multi-page adaptive preprocessing; production PDF flow is unchanged."""
from __future__ import annotations

import time
from typing import Any

import cv2
import numpy as np

from app.services.invoice_preprocessing_service import InvoicePreprocessingError, load_image
from experiments.ocr_phase9d.adaptive import AdaptiveConfig, AdaptivePreprocessResult, adaptive_preprocess_image


IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".tiff", ".bmp", ".webp"}


def adaptive_preprocess_document(
    content: bytes,
    extension: str,
    config: AdaptiveConfig | None = None,
    pdf_dpi: int = 200,
) -> list[AdaptivePreprocessResult]:
    """Decode an image or render every PDF page, then adapt each page separately.

    The source bytes remain owned by the caller and are never rewritten. Each
    result retains an untouched pixel copy of its decoded original page.
    """
    extension = extension.lower()
    if not content:
        raise InvoicePreprocessingError("Invoice document is empty")
    if extension in IMAGE_EXTENSIONS:
        decode_started = time.perf_counter()
        image = load_image(content)
        decode_ms = (time.perf_counter() - decode_started) * 1000.0
        result = adaptive_preprocess_image(image, config)
        result.stage_latencies_ms["image_loading_decoding_ms"] = decode_ms
        return [result]
    if extension == ".pdf":
        decode_started = time.perf_counter()
        try:
            from pdf2image import convert_from_bytes
            pages = convert_from_bytes(content, dpi=int(pdf_dpi))
        except Exception as exc:
            raise InvoicePreprocessingError(f"Could not render invoice PDF for experimental preprocessing: {exc}") from exc
        if not pages:
            raise InvoicePreprocessingError("Invoice PDF contains no pages")
        render_ms = (time.perf_counter() - decode_started) * 1000.0
        results = []
        for page_index, page in enumerate(pages):
            convert_started = time.perf_counter()
            rgb = np.asarray(page)
            if rgb.ndim != 3 or rgb.shape[2] < 3:
                raise InvoicePreprocessingError("Rendered PDF page has unsupported channel layout")
            bgr = cv2.cvtColor(rgb[:, :, :3], cv2.COLOR_RGB2BGR)
            conversion_ms = (time.perf_counter() - convert_started) * 1000.0
            result = adaptive_preprocess_image(bgr, config)
            result.stage_latencies_ms["image_loading_decoding_ms"] = (render_ms if page_index == 0 else 0.0) + conversion_ms
            results.append(result)
        return results
    raise InvoicePreprocessingError(f"Unsupported invoice extension: {extension}")
