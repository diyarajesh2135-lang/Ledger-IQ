"""PaddleOCR adapter for invoice pages."""
import os
from typing import Any, List, Optional

from app.models.invoice_schemas import OCRResult, OCRToken


class InvoiceOCRUnavailableError(RuntimeError):
    pass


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
