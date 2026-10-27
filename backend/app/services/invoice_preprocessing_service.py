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


def correct_skew(binary: np.ndarray) -> np.ndarray:
    points = np.column_stack(np.where(binary < 255))
    if len(points) < 20:
        return binary.copy()
    angle = cv2.minAreaRect(points)[-1]
    if angle < -45:
        angle = 90 + angle
    if abs(angle) < 0.5:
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


def preprocess_document(content: bytes, extension: str) -> List[np.ndarray]:
    extension = extension.lower()
    if extension in {".jpg", ".jpeg", ".png", ".tiff", ".bmp", ".webp"}:
        return [preprocess_image(load_image(content))]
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
            images.append(preprocess_image(image))
        return images
    raise InvoicePreprocessingError(f"Unsupported invoice extension: {extension}")
