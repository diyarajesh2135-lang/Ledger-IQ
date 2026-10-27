"""
Validation for uploaded financial-transaction files.

This module is deliberately narrow: it only checks that a file is safe and
structurally sane to parse (extension, size, non-empty, readable as a
table). Business-level cleaning lives in `preprocessing.py`.
"""
import io
from pathlib import Path
from typing import Tuple

import pandas as pd

from app.config import Settings
from app.core.exceptions import (
    EmptyFileError,
    FileTooLargeError,
    FileValidationError,
    UnsupportedFileTypeError,
)
from app.logging_config import get_logger

logger = get_logger(__name__)


def validate_extension(filename: str, settings: Settings) -> str:
    if not filename or Path(filename).name != filename or "\x00" in filename:
        raise FileValidationError("Unsafe upload filename.", details={"filename": filename})
    suffix = Path(filename).suffix.lower()
    if suffix not in settings.ALLOWED_UPLOAD_EXTENSIONS:
        raise UnsupportedFileTypeError(
            f"Unsupported file type '{suffix or '(none)'}'. "
            f"Allowed types: {', '.join(settings.ALLOWED_UPLOAD_EXTENSIONS)}.",
            details={"filename": filename, "extension": suffix},
        )
    return suffix


def validate_size(content: bytes, settings: Settings) -> None:
    size_mb = len(content) / (1024 * 1024)
    if size_mb > settings.MAX_UPLOAD_SIZE_MB:
        raise FileTooLargeError(
            f"File is {size_mb:.2f} MB, which exceeds the "
            f"{settings.MAX_UPLOAD_SIZE_MB} MB limit.",
            details={"size_mb": round(size_mb, 2), "limit_mb": settings.MAX_UPLOAD_SIZE_MB},
        )
    if len(content) == 0:
        raise EmptyFileError("The uploaded file is empty.")


def parse_to_dataframe(content: bytes, filename: str, extension: str) -> pd.DataFrame:
    """Parse raw bytes into a DataFrame, raising FileValidationError on failure."""
    buffer = io.BytesIO(content)
    try:
        if extension == ".csv":
            df = pd.read_csv(buffer)
        else:  # .xlsx / .xls
            df = pd.read_excel(buffer)
    except Exception as exc:  # noqa: BLE001 - we deliberately convert any parse error
        logger.warning("Failed to parse uploaded file '%s': %s", filename, exc)
        raise FileValidationError(
            f"Could not parse '{filename}' as a table. "
            f"Ensure it is a valid, non-corrupted CSV/Excel file.",
            details={"parser_error": str(exc)},
        ) from exc

    if df.empty or df.shape[1] == 0:
        raise EmptyFileError(
            f"'{filename}' was parsed but contains no data rows/columns."
        )

    return df


def validate_row_limit(df: pd.DataFrame, settings: Settings, filename: str) -> None:
    if len(df) > settings.MAX_ROWS_PER_UPLOAD:
        raise FileValidationError(
            f"'{filename}' has {len(df)} rows, exceeding the "
            f"{settings.MAX_ROWS_PER_UPLOAD} row limit for a single upload.",
            details={"row_count": len(df), "limit": settings.MAX_ROWS_PER_UPLOAD},
        )


def validate_and_parse_upload(
    content: bytes, filename: str, settings: Settings
) -> Tuple[pd.DataFrame, str]:
    """Run the full validation pipeline and return (dataframe, extension)."""
    extension = validate_extension(filename, settings)
    validate_size(content, settings)
    df = parse_to_dataframe(content, filename, extension)
    validate_row_limit(df, settings, filename)
    logger.info(
        "Validated upload '%s': %d rows, %d columns", filename, len(df), df.shape[1]
    )
    return df, extension
