"""Shared upload hardening independent of business-specific parsers."""
import re
from pathlib import Path
from typing import Optional

from app.config import Settings
from app.core.exceptions import EmptyFileError, FileTooLargeError, FileValidationError
from app.services import security_logging_service

_SUSPICIOUS = re.compile(r"(?:\.\.|%2e%2e|%2f|%5c|\x00|[\\/])", re.IGNORECASE)


def validate_filename(filename: Optional[str], request=None, settings: Optional[Settings] = None) -> str:
    value = (filename or "").strip()
    if not value or _SUSPICIOUS.search(value) or Path(value).name != value:
        security_logging_service.record_event("SUSPICIOUS_PATH_TRAVERSAL_ATTEMPT", result="BLOCKED", reason="unsafe upload filename", request=request, metadata={"filename_length": len(value)}, settings=settings)
        raise FileValidationError("The uploaded filename is unsafe.")
    if len(value) > 255 or any(ord(character) < 32 for character in value):
        raise FileValidationError("The uploaded filename is invalid.")
    return value


def validate_content_size(content: bytes, settings: Settings, request=None) -> None:
    if not content:
        security_logging_service.record_event("FILE_UPLOAD_REJECTED", result="BLOCKED", reason="empty upload", request=request, settings=settings)
        raise EmptyFileError("The uploaded file is empty.")
    if len(content) > settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024:
        security_logging_service.record_event("FILE_UPLOAD_REJECTED", result="BLOCKED", reason="upload exceeds configured size", request=request, settings=settings)
        raise FileTooLargeError("The uploaded file exceeds the configured size limit.")
