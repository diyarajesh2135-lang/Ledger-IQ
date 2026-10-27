"""
Custom exceptions and their FastAPI exception handlers.

Every error the API can raise deliberately (as opposed to an unexpected bug)
should be one of these, so clients always get a consistent JSON error shape:

    {
        "error": "FileValidationError",
        "message": "...human readable...",
        "details": { ... optional structured info ... }
    }
"""
from typing import Any, Dict, Optional

from fastapi import Request, status
from fastapi.responses import JSONResponse

from app.logging_config import get_logger

logger = get_logger(__name__)


class AppError(Exception):
    """Base class for all deliberately-raised application errors."""

    status_code: int = status.HTTP_400_BAD_REQUEST

    def __init__(self, message: str, details: Optional[Dict[str, Any]] = None):
        self.message = message
        self.details = details or {}
        super().__init__(message)


class FileValidationError(AppError):
    """Raised when an uploaded file fails structural/format validation."""

    status_code = status.HTTP_422_UNPROCESSABLE_ENTITY


class UnsupportedFileTypeError(AppError):
    """Raised when the uploaded file extension is not supported."""

    status_code = status.HTTP_415_UNSUPPORTED_MEDIA_TYPE


class FileTooLargeError(AppError):
    """Raised when the uploaded file exceeds the configured size limit."""

    status_code = status.HTTP_413_REQUEST_ENTITY_TOO_LARGE


class EmptyFileError(AppError):
    """Raised when the uploaded file has no usable data rows."""

    status_code = status.HTTP_422_UNPROCESSABLE_ENTITY


class DatasetNotFoundError(AppError):
    """Raised when a requested processed dataset id does not exist."""

    status_code = status.HTTP_404_NOT_FOUND


class DocumentValidationError(AppError):
    """Raised when an uploaded RAG knowledge-base document fails validation
    (unsupported type, empty, corrupted, unreadable)."""

    status_code = status.HTTP_422_UNPROCESSABLE_ENTITY


class DuplicateDocumentError(AppError):
    """Raised when an uploaded document's content checksum matches a
    document already indexed."""

    status_code = status.HTTP_409_CONFLICT


class DocumentNotFoundError(AppError):
    """Raised when a requested RAG document id does not exist."""

    status_code = status.HTTP_404_NOT_FOUND


async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    logger.warning(
        "Handled application error on %s %s: %s",
        request.method, request.url.path, exc.message,
    )
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": exc.__class__.__name__,
            "message": exc.message,
            "details": exc.details,
        },
    )


async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception(
        "Unhandled exception on %s %s", request.method, request.url.path
    )
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "error": "InternalServerError",
            "message": "An unexpected error occurred while processing the request.",
            "details": {},
        },
    )
