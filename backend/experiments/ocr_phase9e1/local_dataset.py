"""Local-only importer and validator for annotated invoice/receipt documents.

Raw files are never copied or transmitted by this module. It returns resolved
paths only to the in-process benchmark; output artifacts must remain outside
the project tree.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
from typing import Any


SUPPORTED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".webp", ".pdf"}
REQUIRED_COLUMNS = {
    "document_id", "file", "document_origin", "reference_text", "invoice_number", "date",
    "subtotal", "tax", "total",
}
OPTIONAL_COLUMNS = {"document_type", "split"}
DOCUMENT_TYPES = {"invoice", "receipt", "other", "unknown"}
DOCUMENT_ORIGINS = {"real", "fixture"}
SPLITS = {"development", "final"}
_MONEY = re.compile(r"^-?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d{1,2})?$")
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_WINDOWS_DRIVE = re.compile(r"^[A-Za-z]:")


@dataclass(frozen=True)
class LocalDocument:
    """Validated row; private ID/path stay in memory and are not benchmark output."""

    document_id: str
    relative_file: str
    path: Path
    origin: str
    document_type: str
    split: str
    reference_text: str
    ground_truth_fields: dict[str, str | None]


@dataclass
class DatasetValidation:
    root: Path
    annotation_file: Path
    documents: list[LocalDocument]
    errors: list[str]
    warnings: list[str]

    @property
    def valid(self) -> bool:
        return not self.errors and bool(self.documents)


def _inside(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def _parse_money(raw: str, row_number: int, column: str, errors: list[str]) -> str | None:
    value = raw.strip()
    if not value:
        return None
    if not _MONEY.fullmatch(value):
        errors.append(f"row {row_number}: {column} must be a plain decimal amount (e.g. 1234.56); got invalid format")
        return None
    try:
        amount = Decimal(value.replace(",", ""))
        if not amount.is_finite() or abs(amount) > Decimal("1000000000000"):
            raise InvalidOperation
        if amount == 0:
            return "0.00"
        return f"{amount.quantize(Decimal('0.01')):.2f}"
    except (InvalidOperation, ValueError):
        errors.append(f"row {row_number}: {column} is outside the supported finite monetary range")
        return None


def _parse_date(raw: str, row_number: int, errors: list[str]) -> str | None:
    value = raw.strip()
    if not value:
        return None
    if not _ISO_DATE.fullmatch(value):
        errors.append(f"row {row_number}: date must use unambiguous ISO format YYYY-MM-DD")
        return None
    try:
        date.fromisoformat(value)
        return value
    except ValueError:
        errors.append(f"row {row_number}: date is not a valid calendar date")
        return None


def _resolve_relative_file(root: Path, raw: str, row_number: int, errors: list[str]) -> tuple[str, Path] | None:
    value = raw.strip().replace("\\", "/")
    pure = PurePosixPath(value)
    if not value or pure.is_absolute() or _WINDOWS_DRIVE.match(value) or ".." in pure.parts:
        errors.append(f"row {row_number}: file must be a safe relative path contained by --data-root")
        return None
    rel = PurePosixPath(*(part for part in pure.parts if part not in ("", "."))).as_posix()
    if not rel or rel == ".":
        errors.append(f"row {row_number}: file path is empty")
        return None
    path = (root / Path(*PurePosixPath(rel).parts)).resolve(strict=False)
    if not _inside(path, root):
        errors.append(f"row {row_number}: file resolves outside --data-root")
        return None
    if path.suffix.lower() not in SUPPORTED_EXTENSIONS:
        errors.append(f"row {row_number}: unsupported file extension; accepted: {', '.join(sorted(SUPPORTED_EXTENSIONS))}")
        return None
    if not path.is_file():
        errors.append(f"row {row_number}: referenced file is missing or not a regular file: {rel}")
        return None
    return rel, path


def validate_local_dataset(
    data_root: str | Path,
    annotation_file: str | Path,
    split: str | None = None,
) -> DatasetValidation:
    """Validate a UTF-8 CSV without copying, uploading, or silently dropping rows.

    Required columns: document_id,file,reference_text,invoice_number,date,
    subtotal,tax,total. Empty field cells mean unavailable. Optional columns
    document_type (invoice/receipt/other/unknown) and split (development/final).
    """
    errors: list[str] = []
    warnings: list[str] = []
    root = Path(data_root).expanduser().resolve(strict=False)
    annotation = Path(annotation_file).expanduser().resolve(strict=False)
    if not root.is_dir():
        return DatasetValidation(root, annotation, [], [f"data root is not a directory: {root}"], warnings)
    if not annotation.is_file():
        return DatasetValidation(root, annotation, [], [f"annotation CSV does not exist: {annotation}"], warnings)
    if split is not None and split not in SPLITS:
        return DatasetValidation(root, annotation, [], ["split must be 'development' or 'final'"], warnings)

    documents: list[LocalDocument] = []
    seen_ids: set[str] = set()
    seen_files: set[str] = set()
    try:
        with annotation.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            headers = set(reader.fieldnames or [])
            missing_headers = sorted(REQUIRED_COLUMNS - headers)
            if missing_headers:
                return DatasetValidation(root, annotation, [], ["missing required CSV columns: " + ", ".join(missing_headers)], warnings)
            for row_number, row in enumerate(reader, start=2):
                if row is None or all(value is None or not str(value).strip() for value in row.values() if value is not None):
                    continue
                if None in row:
                    errors.append(f"row {row_number}: too many CSV values for the declared header")
                    continue
                document_id = (row.get("document_id") or "").strip()
                if not document_id:
                    errors.append(f"row {row_number}: document_id is required")
                    continue
                if document_id in seen_ids:
                    errors.append(f"row {row_number}: duplicate document_id")
                seen_ids.add(document_id)

                resolved = _resolve_relative_file(root, row.get("file") or "", row_number, errors)
                if resolved is None:
                    continue
                relative_file, path = resolved
                normalized_rel = str(path)
                if normalized_rel in seen_files:
                    errors.append(f"row {row_number}: the same file is referenced by more than one annotation")
                seen_files.add(normalized_rel)

                origin = (row.get("document_origin") or "").strip().casefold()
                if origin not in DOCUMENT_ORIGINS:
                    errors.append(f"row {row_number}: document_origin must be explicitly set to real or fixture")
                    continue
                document_type = (row.get("document_type") or "unknown").strip().casefold() or "unknown"
                if document_type not in DOCUMENT_TYPES:
                    errors.append(f"row {row_number}: document_type must be invoice, receipt, other, or unknown")
                    continue
                row_split = (row.get("split") or "final").strip().casefold() or "final"
                if row_split not in SPLITS:
                    errors.append(f"row {row_number}: split must be development or final")
                    continue
                reference_text = row.get("reference_text")
                if reference_text is None:
                    errors.append(f"row {row_number}: reference_text column value is malformed")
                    continue

                invoice_date = _parse_date(row.get("date") or "", row_number, errors)
                subtotal = _parse_money(row.get("subtotal") or "", row_number, "subtotal", errors)
                tax = _parse_money(row.get("tax") or "", row_number, "tax", errors)
                total = _parse_money(row.get("total") or "", row_number, "total", errors)
                invoice_number = (row.get("invoice_number") or "").strip() or None
                fields = {
                    "invoice_number": invoice_number,
                    "invoice_date": invoice_date,
                    "subtotal": subtotal,
                    "total_tax": tax,
                    "total_amount": total,
                }
                if split is None or row_split == split:
                    documents.append(LocalDocument(
                        document_id=document_id,
                        relative_file=relative_file,
                        path=path,
                        origin=origin,
                        document_type=document_type,
                        split=row_split,
                        reference_text=str(reference_text),
                        ground_truth_fields=fields,
                    ))
    except (OSError, UnicodeError, csv.Error) as exc:
        errors.append(f"could not read annotation CSV ({type(exc).__name__})")

    if not errors and not documents:
        suffix = f" in split {split!r}" if split else ""
        errors.append(f"no annotated documents selected{suffix}")
    if errors:
        return DatasetValidation(root, annotation, [], errors, warnings)
    return DatasetValidation(root, annotation, documents, errors, warnings)


def summarize_validation(validation: DatasetValidation) -> dict[str, Any]:
    from collections import Counter
    type_counts = Counter(document.document_type for document in validation.documents)
    origin_counts = Counter(document.origin for document in validation.documents)
    split_counts = Counter(document.split for document in validation.documents)
    extension_counts = Counter(document.path.suffix.lower() for document in validation.documents)
    return {
        "valid": validation.valid,
        "document_count": len(validation.documents),
        "document_type_counts": dict(sorted(type_counts.items())),
        "document_origin_counts": dict(sorted(origin_counts.items())),
        "split_counts": dict(sorted(split_counts.items())),
        "file_extension_counts": dict(sorted(extension_counts.items())),
        "errors": list(validation.errors),
        "warnings": list(validation.warnings),
        "raw_documents_copied": False,
        "network_access_used": False,
    }


def write_private_manifest(validation: DatasetValidation, output_path: str | Path) -> Path:
    """Write a private local path/ID manifest; never write it under the code tree."""
    if not validation.valid:
        raise ValueError("cannot write an import manifest for an invalid dataset")
    output = Path(output_path).expanduser().resolve(strict=False)
    project_root = Path(__file__).resolve().parents[3]
    if _inside(output, project_root):
        raise ValueError("private import manifests must be outside the project/checkpoint tree")
    if _inside(output, validation.root):
        raise ValueError("private import manifests must be outside the raw document directory")
    records = []
    for document in sorted(validation.documents, key=lambda item: item.document_id):
        digest = hashlib.sha256(document.path.read_bytes()).hexdigest()
        records.append({
            "document_id": document.document_id,
            "relative_file": document.relative_file,
            "sha256": digest,
            "size_bytes": document.path.stat().st_size,
            "document_origin": document.origin,
            "document_type": document.document_type,
            "split": document.split,
        })
    payload = {
        "schema_version": "phase9e1-local-import-v1",
        "data_root": str(validation.root),
        "annotation_csv": str(validation.annotation_file),
        "document_count": len(records),
        "records": records,
        "note": "Private local metadata only; raw files and annotation text were not copied.",
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    temp = output.with_suffix(output.suffix + ".tmp")
    temp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temp.replace(output)
    return output
