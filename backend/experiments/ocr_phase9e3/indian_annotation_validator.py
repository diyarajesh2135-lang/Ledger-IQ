"""Local-only validation for Phase 9E.3 Indian annotation JSONL files."""
from __future__ import annotations

from collections import Counter
import argparse
from datetime import date
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path, PurePosixPath
import re
from typing import Any

from experiments.ocr_phase9e3.indian_financials import parse_money
from experiments.ocr_phase9e1.local_dataset import SUPPORTED_EXTENSIONS


FIELD_NAMES = (
    "supplier_name", "supplier_address", "supplier_gstin", "recipient_name", "recipient_address",
    "recipient_gstin", "invoice_number", "invoice_date", "hsn_or_sac", "line_items", "taxable_value",
    "discount_amount", "cgst", "sgst", "utgst", "igst", "cess", "other_charges", "total_amount",
    "credit_debit_note_reference", "irn", "qr_data",
)
MONEY_FIELDS = {"taxable_value", "discount_amount", "cgst", "sgst", "utgst", "igst", "cess", "other_charges", "total_amount", "unit_price", "discount", "taxable_value", "tax_rate_as_printed", "tax_amount"}
_NORMALIZED_MONEY = re.compile(r"^-?(?:0|[1-9]\d*)(?:\.\d{1,2})?$")
_WINDOWS_DRIVE = re.compile(r"^[A-Za-z]:")
_DOCUMENT_TYPES = {"tax_invoice", "bill_of_supply", "credit_note", "debit_note", "receipt", "other", "unknown"}
_SPLITS = {"unassigned", "development", "final"}
_FIELD_STATES = {"available", "unavailable", "not_present", "not_applicable", "ambiguous", "unreadable"}


def _safe_file(data_root: Path, raw: Any) -> Path | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    normalized = raw.strip().replace("\\", "/")
    pure = PurePosixPath(normalized)
    if pure.is_absolute() or _WINDOWS_DRIVE.match(normalized) or ".." in pure.parts:
        return None
    candidate = (data_root / Path(*[part for part in pure.parts if part not in ("", ".")])).resolve(strict=False)
    try:
        candidate.relative_to(data_root)
    except ValueError:
        return None
    if candidate.suffix.lower() not in SUPPORTED_EXTENSIONS or not candidate.is_file():
        return None
    return candidate


def _valid_field(field: Any, *, row: int, name: str, errors: list[str]) -> None:
    if not isinstance(field, dict):
        errors.append(f"row {row}: field {name} must be an object")
        return
    status = field.get("status")
    if status not in _FIELD_STATES:
        errors.append(f"row {row}: field {name} has an unsupported availability status")
        return
    raw = field.get("raw_value")
    normalized = field.get("normalized_value")
    evidence = field.get("evidence")
    if not isinstance(evidence, list):
        errors.append(f"row {row}: field {name} evidence must be an array")
        evidence = []
    if status == "available":
        if not isinstance(raw, str) or not raw.strip() or not isinstance(normalized, str) or not normalized.strip():
            errors.append(f"row {row}: available field {name} requires raw and normalized values")
        if not evidence:
            errors.append(f"row {row}: available field {name} requires page evidence")
        for item in evidence:
            if not isinstance(item, dict) or not isinstance(item.get("page_number"), int) or item["page_number"] < 1:
                errors.append(f"row {row}: field {name} has invalid page evidence")
                break
        if name in MONEY_FIELDS and isinstance(normalized, str):
            if not _NORMALIZED_MONEY.fullmatch(normalized):
                errors.append(f"row {row}: field {name} normalized amount must be a plain decimal string")
            else:
                try:
                    amount = Decimal(normalized)
                    if not amount.is_finite() or abs(amount) > Decimal("1000000000000"):
                        raise InvalidOperation
                    if amount.as_tuple().exponent < -2:
                        raise InvalidOperation
                except (InvalidOperation, ValueError):
                    errors.append(f"row {row}: field {name} normalized amount is outside the supported precision/range")
            if isinstance(raw, str):
                parsed = parse_money(raw)
                if parsed.amount is None:
                    errors.append(f"row {row}: available monetary field {name} has an unparseable raw value; mark ambiguous/unreadable or adjudicate locally")
                elif normalized and parsed.amount != Decimal(normalized):
                    errors.append(f"row {row}: field {name} raw and normalized amounts do not match")
                elif parsed.needs_human_review and field.get("reviewer_status") != "adjudicated":
                    errors.append(f"row {row}: field {name} uses a review-required grouping/symbol and must be adjudicated")
        if name == "invoice_date" and isinstance(normalized, str):
            try:
                parsed_date = date.fromisoformat(normalized)
                if parsed_date.isoformat() != normalized:
                    raise ValueError
            except ValueError:
                errors.append(f"row {row}: available invoice_date must normalize to an unambiguous YYYY-MM-DD date")
    else:
        if normalized is not None:
            errors.append(f"row {row}: non-available field {name} must have null normalized_value")
        if status == "not_present" and not (
            field.get("annotator_confirmed_absence") is True
            and field.get("reviewer_status") in {"reviewed", "adjudicated"}
        ):
            errors.append(f"row {row}: not_present field {name} requires reviewed human confirmation")


def validate_indian_annotations(data_root: str | Path, annotations_path: str | Path) -> dict[str, Any]:
    """Validate an authorized local JSONL dataset without copying or serializing values."""
    root = Path(data_root).expanduser().resolve(strict=False)
    annotation = Path(annotations_path).expanduser().resolve(strict=False)
    errors: list[str] = []
    warnings: list[str] = []
    project_root = Path(__file__).resolve().parents[3]
    if root == project_root or project_root in root.parents or annotation == project_root or project_root in annotation.parents:
        return {
            "valid": False, "document_count": 0,
            "errors": ["raw documents and annotations must remain outside the project/checkpoint tree"],
            "warnings": [], "network_access_used": False,
        }
    type_counts: Counter[str] = Counter()
    split_counts: Counter[str] = Counter()
    origins: Counter[str] = Counter()
    seen_ids: set[str] = set()
    seen_files: set[Path] = set()
    row_count = 0
    if not root.is_dir():
        return {"valid": False, "document_count": 0, "errors": ["data root is not a directory"], "warnings": [], "network_access_used": False}
    if not annotation.is_file():
        return {"valid": False, "document_count": 0, "errors": ["annotation file does not exist"], "warnings": [], "network_access_used": False}

    try:
        with annotation.open("r", encoding="utf-8-sig") as handle:
            for row_number, line in enumerate(handle, start=1):
                if not line.strip():
                    continue
                row_count += 1
                try:
                    item = json.loads(line)
                except json.JSONDecodeError:
                    errors.append(f"row {row_number}: invalid JSON")
                    continue
                if not isinstance(item, dict):
                    errors.append(f"row {row_number}: document record must be an object")
                    continue
                if item.get("schema_version") != "phase9e3-india-annotation-v1":
                    errors.append(f"row {row_number}: unsupported schema_version")
                document_id = item.get("document_id")
                if not isinstance(document_id, str) or not document_id.strip():
                    errors.append(f"row {row_number}: document_id is required")
                elif document_id in seen_ids:
                    errors.append(f"row {row_number}: duplicate document_id")
                else:
                    seen_ids.add(document_id)

                path = _safe_file(root, item.get("file"))
                if path is None:
                    errors.append(f"row {row_number}: unsafe, missing, or unsupported document file")
                elif path in seen_files:
                    errors.append(f"row {row_number}: the same file is referenced more than once")
                else:
                    seen_files.add(path)

                document_type = item.get("document_type")
                split = item.get("split")
                if document_type not in _DOCUMENT_TYPES:
                    errors.append(f"row {row_number}: unsupported document_type")
                else:
                    type_counts[document_type] += 1
                if item.get("currency") not in {"INR", "other", "unknown"}:
                    errors.append(f"row {row_number}: currency must be INR, other, or unknown")
                if split not in _SPLITS:
                    errors.append(f"row {row_number}: unsupported split")
                else:
                    split_counts[split] += 1
                    if split == "unassigned":
                        warnings.append(f"row {row_number}: split remains unassigned")

                provenance = item.get("provenance")
                if not isinstance(provenance, dict):
                    errors.append(f"row {row_number}: provenance is required")
                else:
                    source_kind = provenance.get("source_kind")
                    authorization = provenance.get("authorization_status")
                    if authorization != "authorized":
                        errors.append(f"row {row_number}: document is not explicitly authorized")
                    if source_kind not in {"business_document_with_permission", "public_dataset", "synthetic_fixture", "unknown"}:
                        errors.append(f"row {row_number}: unsupported provenance source_kind")
                    if source_kind in {"business_document_with_permission", "public_dataset"} and not provenance.get("authorization_reference"):
                        errors.append(f"row {row_number}: private authorization/license reference is required")
                    if source_kind == "unknown":
                        errors.append(f"row {row_number}: unknown provenance cannot be benchmarked")
                    origins[source_kind if source_kind in {"business_document_with_permission", "public_dataset", "synthetic_fixture", "unknown"} else "unknown"] += 1

                reference = item.get("reference_text")
                if not isinstance(reference, dict) or reference.get("status") not in {"available", "unavailable", "not_applicable", "ambiguous", "unreadable"}:
                    errors.append(f"row {row_number}: reference_text status is invalid")
                elif reference["status"] == "available":
                    if not isinstance(reference.get("text"), str) or not reference["text"]:
                        errors.append(f"row {row_number}: available reference_text must be non-empty")
                elif reference.get("text") is not None:
                    errors.append(f"row {row_number}: unavailable reference_text must be null")

                fields = item.get("fields")
                if not isinstance(fields, dict):
                    errors.append(f"row {row_number}: fields object is required")
                    continue
                for field_name in FIELD_NAMES:
                    if field_name not in fields:
                        errors.append(f"row {row_number}: required field {field_name} is missing")
                    elif field_name != "line_items":
                        _valid_field(fields[field_name], row=row_number, name=field_name, errors=errors)
                line_items = fields.get("line_items")
                if not isinstance(line_items, list):
                    errors.append(f"row {row_number}: line_items must be an array")
                else:
                    for index, line_item in enumerate(line_items):
                        if not isinstance(line_item, dict):
                            errors.append(f"row {row_number}: line item {index + 1} must be an object")
                            continue
                        for nested in ("description", "hsn_or_sac", "quantity", "unit", "unit_price", "discount", "taxable_value", "tax_rate_as_printed", "tax_amount"):
                            if nested not in line_item:
                                errors.append(f"row {row_number}: line item {index + 1} is missing {nested}")
                            else:
                                _valid_field(line_item[nested], row=row_number, name=nested, errors=errors)
    except (OSError, UnicodeError) as exc:
        errors.append(f"could not read annotation file ({type(exc).__name__})")

    if row_count == 0:
        errors.append("annotation file contains no document records")
    return {
        "valid": not errors,
        "document_count": row_count,
        "document_type_counts": dict(sorted(type_counts.items())),
        "split_counts": dict(sorted(split_counts.items())),
        "provenance_kind_counts": dict(sorted(origins.items())),
        "errors": errors,
        "warnings": warnings,
        "raw_documents_copied": False,
        "network_access_used": False,
        "raw_values_serialized": False,
        "private_ids_or_paths_serialized": False,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate local India-first financial-document annotation JSONL.")
    parser.add_argument("--data-root", required=True, help="Private local directory containing authorized documents")
    parser.add_argument("--annotations", required=True, help="Private local JSONL annotation file")
    args = parser.parse_args(argv)
    result = validate_indian_annotations(args.data_root, args.annotations)
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["valid"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
