"""
RAG document ingestion: validation + real text extraction for .txt/.pdf/.docx.

Every extractor here actually reads the file's real content — nothing is
mocked or hardcoded. Checksums are computed to detect duplicate uploads.
"""
import hashlib
import io
from pathlib import Path
from typing import Optional, Tuple

import pypdf
from docx import Document as DocxDocument

from app.config import Settings
from app.core.exceptions import DocumentValidationError
from app.logging_config import get_logger

logger = get_logger(__name__)


def validate_extension(filename: str, settings: Settings) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix not in settings.RAG_ALLOWED_EXTENSIONS:
        raise DocumentValidationError(
            f"Unsupported document type '{suffix or '(none)'}'. "
            f"Allowed types: {', '.join(settings.RAG_ALLOWED_EXTENSIONS)}.",
            details={"filename": filename, "extension": suffix},
        )
    return suffix


def compute_checksum(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _extract_txt(content: bytes, filename: str) -> Tuple[str, Optional[int]]:
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        try:
            text = content.decode("latin-1")
        except Exception as exc:  # noqa: BLE001
            raise DocumentValidationError(
                f"Could not decode '{filename}' as text (tried UTF-8 and Latin-1).",
                details={"decode_error": str(exc)},
            ) from exc
    return text, None


def _extract_pdf(content: bytes, filename: str) -> Tuple[str, Optional[int]]:
    try:
        reader = pypdf.PdfReader(io.BytesIO(content))
        pages_text = [page.extract_text() or "" for page in reader.pages]
    except Exception as exc:  # noqa: BLE001
        raise DocumentValidationError(
            f"Could not parse '{filename}' as a valid PDF: {exc}",
            details={"parser_error": str(exc)},
        ) from exc
    return "\n\n".join(pages_text), len(pages_text)


def _extract_docx(content: bytes, filename: str) -> Tuple[str, Optional[int]]:
    try:
        doc = DocxDocument(io.BytesIO(content))
        paragraphs = [p.text for p in doc.paragraphs if p.text and p.text.strip()]
    except Exception as exc:  # noqa: BLE001
        raise DocumentValidationError(
            f"Could not parse '{filename}' as a valid DOCX: {exc}",
            details={"parser_error": str(exc)},
        ) from exc
    return "\n\n".join(paragraphs), None


def extract_text(content: bytes, filename: str, extension: str) -> Tuple[str, Optional[int]]:
    """Returns (extracted_text, page_count_or_None)."""
    if extension == ".txt":
        text, pages = _extract_txt(content, filename)
    elif extension == ".pdf":
        text, pages = _extract_pdf(content, filename)
    elif extension == ".docx":
        text, pages = _extract_docx(content, filename)
    else:
        raise DocumentValidationError(f"Unsupported extension '{extension}'.")

    if not text or not text.strip():
        raise DocumentValidationError(
            f"'{filename}' was parsed but contains no extractable text.",
            details={"filename": filename},
        )
    return text, pages


def validate_and_extract(
    content: bytes, filename: str, settings: Settings
) -> Tuple[str, str, Optional[int], str]:
    """
    Full validation + extraction pipeline.
    Returns (extracted_text, extension, page_count, checksum).
    """
    if len(content) == 0:
        raise DocumentValidationError(f"'{filename}' is empty.")

    extension = validate_extension(filename, settings)
    checksum = compute_checksum(content)
    text, page_count = extract_text(content, filename, extension)

    logger.info(
        "Extracted %d chars from '%s' (%s, %s pages)",
        len(text), filename, extension, page_count if page_count is not None else "N/A",
    )
    return text, extension, page_count, checksum


def save_raw_document(content: bytes, document_id: str, extension: str, settings: Settings) -> Path:
    path = settings.RAG_DOCUMENTS_DIR / f"{document_id}{extension}"
    path.write_bytes(content)
    return path

