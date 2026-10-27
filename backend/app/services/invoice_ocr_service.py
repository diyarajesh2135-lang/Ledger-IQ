"""PaddleOCR adapter for invoice pages."""
import os
from typing import Any, List, Optional

from app.models.invoice_schemas import OCRResult, OCRToken


class InvoiceOCRUnavailableError(RuntimeError):
    pass


# A digital (not scanned) PDF already contains its characters. Reading that text layer is
# exact and needs no OCR model; scanned PDFs and images still go through PaddleOCR.
MIN_TEXT_LAYER_CHARS = 40


def pdf_text_layer(content: bytes) -> Optional[List[OCRResult]]:
    """Per-page text of a PDF's embedded text layer, or None if it has (almost) none."""
    import io
    try:
        import pypdf
        reader = pypdf.PdfReader(io.BytesIO(content))
        pages = [(page.extract_text() or "") for page in reader.pages]
    except Exception:  # noqa: BLE001 - unreadable or encrypted PDF: fall back to rendering + OCR
        return None
    if sum(len(p.strip()) for p in pages) < MIN_TEXT_LAYER_CHARS:
        return None
    return [OCRResult(text="\n".join(line.strip() for line in text.splitlines() if line.strip()), page_number=i, engine="pdf_text_layer")
            for i, text in enumerate(pages, start=1)]


def ocr_status() -> dict:
    """Whether image OCR can run here, without loading the (large) model."""
    import importlib.util
    from app.config import get_settings
    preprocessing = get_settings().OCR_PREPROCESSING
    missing = [name for name in ("paddleocr", "paddle") if importlib.util.find_spec(name) is None]
    if missing:
        return {"available": False, "engine": "paddleocr", "pdf_text_layer": True, "preprocessing": preprocessing,
                "reason": f"PaddleOCR is not installed ({', '.join(missing)} missing). Images and scanned PDFs cannot be read; "
                          "digital PDFs are read from their text layer. Install backend/requirements-ocr.txt to enable OCR."}
    return {"available": True, "engine": "paddleocr", "pdf_text_layer": True, "preprocessing": preprocessing,
            "reason": "PaddleOCR is installed. The model is downloaded on first use if it is not cached."}


class InvoiceOCRService:
    def __init__(self, engine: Any = None, lang: str = "en"):
        self._engine = engine
        self.lang = lang

    @property
    def engine(self):
        if self._engine is None:
            try:
                # PaddlePaddle 3.3.1 + PaddleOCR 3.7.0 can select MKLDNN by
                # default on CPU, which triggers a PIR runtime conversion
                # error in this inference path. PaddleX reads this flag when
                # imported, so set it before importing PaddleOCR.
                os.environ.setdefault("PADDLE_PDX_ENABLE_MKLDNN_BYDEFAULT", "False")
                from paddleocr import PaddleOCR
            except ImportError as exc:
                raise InvoiceOCRUnavailableError(
                    "PaddleOCR is not installed or compatible in this environment."
                ) from exc
            # PaddleOCR 3.x removed ``show_log`` and deprecated
            # ``use_angle_cls``; keep construction compatible with the
            # current API while retaining the pretrained OCR engine.
            self._engine = PaddleOCR(lang=self.lang)
        return self._engine

    def recognize_page(self, image: Any, page_number: int = 1) -> OCRResult:
        if hasattr(image, "ndim") and image.ndim == 2:
            import cv2
            image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
        result = self.engine.predict(image) if hasattr(self.engine, "predict") else self.engine.ocr(image)
        # PaddleOCR 3.x returns result objects with a JSON representation;
        # older releases return nested page/line lists. Normalize both forms.
        if result and hasattr(result[0], "json"):
            payload = result[0].json
            payload = payload() if callable(payload) else payload
            if isinstance(payload, str):
                import json
                payload = json.loads(payload)
            data = payload.get("res", payload) if isinstance(payload, dict) else {}
            texts = data.get("rec_texts", [])
            scores = data.get("rec_scores", [])
            boxes = data.get("rec_polys", data.get("dt_polys", []))
            tokens = [
                OCRToken(
                    text=str(text),
                    confidence=max(0.0, min(1.0, float(scores[index]))),
                    bounding_box=boxes[index].tolist() if hasattr(boxes[index], "tolist") else boxes[index],
                    page_number=page_number,
                )
                for index, text in enumerate(texts)
                if index < len(scores)
            ]
            return OCRResult(text="\n".join(token.text for token in tokens), tokens=tokens, page_number=page_number, engine="paddleocr")
        tokens: List[OCRToken] = []
        for line_group in result or []:
            for line in line_group or []:
                if len(line) < 2:
                    continue
                box, detail = line[0], line[1]
                text, confidence = detail[0], float(detail[1])
                tokens.append(OCRToken(text=text, confidence=max(0.0, min(1.0, confidence)), bounding_box=box, page_number=page_number))
        return OCRResult(text="\n".join(token.text for token in tokens), tokens=tokens, page_number=page_number, engine="paddleocr")

    def recognize_document(self, pages: List[Any]) -> List[OCRResult]:
        return [self.recognize_page(page, index) for index, page in enumerate(pages, start=1)]
