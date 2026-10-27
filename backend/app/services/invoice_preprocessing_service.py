"""Deterministic invoice image/PDF preprocessing with OpenCV."""
from io import BytesIO
from typing import List

import cv2
import numpy as np


class InvoicePreprocessingError(ValueError):
    pass


def load_image(content: bytes) -> np.ndarray:
    if not content:
        raise InvoicePreprocessingError("Invoice document is empty")
    image = cv2.imdecode(np.frombuffer(content, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None or image.size == 0:
        raise InvoicePreprocessingError("Uploaded content is not a valid image")
    return image


def resize_image(image: np.ndarray, max_dimension: int = 2400) -> np.ndarray:
    height, width = image.shape[:2]
    scale = min(1.0, max_dimension / max(height, width))
    if scale == 1.0:
        return image.copy()
    return cv2.resize(image, (int(width * scale), int(height * scale)), interpolation=cv2.INTER_AREA)


def to_grayscale(image: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if len(image.shape) == 3 else image.copy()


def reduce_noise(gray: np.ndarray) -> np.ndarray:
    return cv2.GaussianBlur(gray, (3, 3), 0)


def enhance_contrast(gray: np.ndarray) -> np.ndarray:
    return cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(gray)


def threshold_image(gray: np.ndarray) -> np.ndarray:
    return cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]


MIN_DESKEW_DEGREES = 1.0   # below this, measured skew on upright text is noise (~0.5 degrees)
MAX_DESKEW_DEGREES = 15.0  # larger angles are more likely mis-measurement than real skew


def skew_angle(binary: np.ndarray) -> float:
    """Skew of the ink in degrees, in (-45, 45]. minAreaRect takes (x, y) points; its angle
    convention differs between OpenCV versions (OpenCV >= 4.5 reports (0, 90]), so normalise."""
    rows, cols = np.where(binary < 255)
    if len(rows) < 20:
        return 0.0
    angle = float(cv2.minAreaRect(np.column_stack((cols, rows)).astype(np.float32))[-1])
    while angle > 45:
        angle -= 90
    while angle <= -45:
        angle += 90
    return angle


def correct_skew(binary: np.ndarray) -> np.ndarray:
    # Before this fix the angle was read with the old convention from (row, col) points, so an
    # upright page measured ~90 degrees and was rotated off the canvas (labels were lost).
    angle = skew_angle(binary)
    if abs(angle) < MIN_DESKEW_DEGREES or abs(angle) > MAX_DESKEW_DEGREES:
        return binary.copy()
    height, width = binary.shape[:2]
    matrix = cv2.getRotationMatrix2D((width / 2, height / 2), angle, 1.0)
    return cv2.warpAffine(binary, matrix, (width, height), borderValue=255)


def preprocess_image(image: np.ndarray) -> np.ndarray:
    resized = resize_image(image)
    gray = to_grayscale(resized)
    denoised = reduce_noise(gray)
    contrasted = enhance_contrast(denoised)
    return correct_skew(threshold_image(contrasted))


PREPROCESSING_MODES = ("baseline", "adaptive")


def adaptive_preprocess(image: np.ndarray) -> np.ndarray:
    """Phase 9D quality-triggered preprocessing (experiments/ocr_phase9d/adaptive.py): each
    transform runs only when a measured quality problem calls for it; the input is not mutated.
    Evaluated on 100 real CORD v2 receipts: CER -16.3 pp vs the baseline, ~71% more latency
    (docs/phase9e2/PHASE9E2_RESULTS_REPORT.md)."""
    from experiments.ocr_phase9d.adaptive import AdaptiveConfig, adaptive_preprocess_image
    return adaptive_preprocess_image(image, AdaptiveConfig(measure_quality_after=False)).processed_image


def _prepare(image: np.ndarray, mode: str) -> np.ndarray:
    return adaptive_preprocess(image) if mode == "adaptive" else preprocess_image(image)


def preprocess_document(content: bytes, extension: str, mode: str | None = None) -> List[np.ndarray]:
    """Pages ready for OCR. ``mode`` defaults to the OCR_PREPROCESSING setting (baseline | adaptive)."""
    if mode is None:
        from app.config import get_settings
        mode = get_settings().OCR_PREPROCESSING
    mode = (mode or "baseline").lower()
    if mode not in PREPROCESSING_MODES:
        raise InvoicePreprocessingError(f"Unknown OCR_PREPROCESSING '{mode}'; use one of {', '.join(PREPROCESSING_MODES)}")
    extension = extension.lower()
    if extension in {".jpg", ".jpeg", ".png", ".tiff", ".bmp", ".webp"}:
        return [_prepare(load_image(content), mode)]
    if extension == ".pdf":
        try:
            from pdf2image import convert_from_bytes
            pages = convert_from_bytes(content, dpi=200)
        except Exception as exc:
            raise InvoicePreprocessingError(f"Could not render invoice PDF: {exc}") from exc
        if not pages:
            raise InvoicePreprocessingError("Invoice PDF contains no pages")
        images = []
        for page in pages:
            image = cv2.cvtColor(np.asarray(page), cv2.COLOR_RGB2BGR)
            images.append(_prepare(image, mode))
        return images
    raise InvoicePreprocessingError(f"Unsupported invoice extension: {extension}")
