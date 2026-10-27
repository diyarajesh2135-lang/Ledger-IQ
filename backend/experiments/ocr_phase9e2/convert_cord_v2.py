"""Convert pinned public CORD v2 validation/test Parquet shards to Phase 9E.1 CSV.

This script is offline after acquisition. It writes receipt PNGs and annotations
only to an external local data directory; it never sends document bytes anywhere.
"""
from __future__ import annotations

import argparse
from collections import Counter
import csv
from decimal import Decimal, InvalidOperation
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import tempfile
from typing import Any

import pyarrow.parquet as pq


DATASET_ID = "naver-clova-ix/cord-v2"
DATASET_REVISION = "7f0115a4b758a71d6473b8d085751692da2fef98"
PROJECT_ROOT = Path(__file__).resolve().parents[3]
CSV_COLUMNS = [
    "document_id", "file", "document_origin", "document_type", "split",
    "reference_text", "invoice_number", "date", "subtotal", "tax", "total",
]
MONEY_PATTERN = re.compile(r"^-?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d{1,2})?$")
RP_PREFIX = re.compile(r"^Rp\.?\s*", re.IGNORECASE)
IDR_DOT_GROUPS = re.compile(r"^-?\d{1,3}(?:\.\d{3})+$")
IDR_DOT_GROUPS_COMMA_DECIMAL = re.compile(r"^(-?\d{1,3}(?:\.\d{3})+),(\d{1,2})$")
IDR_COMMA_DECIMAL = re.compile(r"^-?\d+,(\d{1,2})$")
SAFE_ID = re.compile(r"^[A-Za-z0-9_-]+$")
SHARDS = {
    "validation": {
        "filename": "validation-00000-of-00001-cc3c5779fe22e8ca.parquet",
        "phase_split": "development",
        "metadata_split": "valid",
        "sha256": "0d0f6dac11fdcc549de2746aa9f53136a3bc22a2a1aff2b0b847f7622ad60c15",
    },
    "test": {
        "filename": "test-00000-of-00001-9c204eb3f4e11791.parquet",
        "phase_split": "final",
        "metadata_split": "test",
        "sha256": "51c65f1788faff392abe2a0b55b023eb23e9be551c509138eaa3a832514224e7",
    },
}
EXPECTED_ROWS_PER_SHARD = 100
FIELD_NAMES = ("invoice_number", "date", "subtotal", "tax", "total")


def _inside(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def _row_id_key(value: Any) -> tuple[int, Any]:
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value)):
        return (0, float(value))
    try:
        return (0, float(str(value)))
    except (TypeError, ValueError):
        return (1, str(value))


def _word_position(word: dict[str, Any]) -> tuple[float, float] | None:
    quad = word.get("quad")
    if not isinstance(quad, dict):
        return None
    try:
        xs = [float(quad[f"x{i}"]) for i in range(1, 5)]
        ys = [float(quad[f"y{i}"]) for i in range(1, 5)]
    except (KeyError, TypeError, ValueError):
        return None
    if not all(math.isfinite(v) for v in (*xs, *ys)):
        return None
    return min(ys), min(xs)


def assemble_reference_text(ground_truth: dict[str, Any]) -> tuple[str, int]:
    """Reassemble CORD valid_line word annotations in deterministic reading order.

    Words sharing row_id are grouped; rows are ordered by vertical coordinate,
    then row_id, and words within each row are ordered left-to-right. If row_id
    is absent, valid_line order is retained as the fallback grouping.
    """
    valid_lines = ground_truth.get("valid_line")
    if not isinstance(valid_lines, list):
        raise ValueError("CORD ground_truth lacks a valid_line text annotation list")

    groups: dict[tuple[str, str], dict[str, Any]] = {}
    word_total = 0
    for line_index, line in enumerate(valid_lines):
        if not isinstance(line, dict) or not isinstance(line.get("words"), list):
            raise ValueError("CORD valid_line contains a malformed line")
        for word_index, word in enumerate(line["words"]):
            if not isinstance(word, dict) or not isinstance(word.get("text"), str):
                raise ValueError("CORD valid_line contains a malformed word transcript")
            text = word["text"].strip()
            if not text:
                continue
            word_total += 1
            row_id = word.get("row_id")
            group_key = ("row", str(row_id)) if row_id is not None else ("line", str(line_index))
            yx = _word_position(word)
            y, x = yx if yx is not None else (float(line_index), float(word_index))
            group = groups.setdefault(group_key, {
                "row_id": row_id,
                "fallback_order": line_index,
                "tokens": [],
                "ys": [],
                "min_x": x,
            })
            group["tokens"].append((x, word_index, text))
            group["ys"].append(y)
            group["min_x"] = min(group["min_x"], x)
    if not groups or word_total == 0:
        raise ValueError("CORD valid_line has no non-empty word transcripts")

    ordered_groups = sorted(
        groups.values(),
        key=lambda group: (
            min(group["ys"]),
            _row_id_key(group["row_id"]) if group["row_id"] is not None else (0, float(group["fallback_order"])),
            group["min_x"],
            group["fallback_order"],
        ),
    )
    lines: list[str] = []
    for group in ordered_groups:
        ordered_words = sorted(group["tokens"], key=lambda item: (item[0], item[1]))
        lines.append(" ".join(text for _, _, text in ordered_words))
    return "\n".join(lines), word_total


def _format_amount(amount: Decimal) -> str:
    if amount == 0:
        return "0"
    if amount == amount.to_integral_value():
        return format(amount.quantize(Decimal("1")), "f")
    return format(amount, "f")


def _money_cell(value: Any) -> tuple[str, str]:
    """Validate/normalize one labeled CORD IDR amount without guessing.

    The official source describes Indonesian receipts. Existing Phase 9E.1
    decimal/grouped-comma values are accepted as-is. Source-specific, unambiguous
    forms are also supported: an ``Rp`` prefix, periods in 3-digit thousands
    groups, and a comma followed by 1-2 decimal digits. Other values stay blank.
    """
    if value is None or value == "":
        return "", "missing"
    if not isinstance(value, str):
        return "", "omitted_non_string_label"
    raw = value.strip()
    if not raw:
        return "", "missing"
    has_rp_prefix = bool(RP_PREFIX.match(raw))
    numeric = RP_PREFIX.sub("", raw, count=1).strip() if has_rp_prefix else raw
    normalized_grouping = False
    normalized_decimal_comma = False

    if IDR_DOT_GROUPS.fullmatch(numeric):
        numeric = numeric.replace(".", "")
        normalized_grouping = True
    else:
        mixed = IDR_DOT_GROUPS_COMMA_DECIMAL.fullmatch(numeric)
        if mixed:
            integer = mixed.group(1).replace(".", "").lstrip("-")
            sign = "-" if mixed.group(1).startswith("-") else ""
            numeric = f"{sign}{integer}.{mixed.group(2)}"
            normalized_grouping = True
            normalized_decimal_comma = True
        else:
            decimal_comma = IDR_COMMA_DECIMAL.fullmatch(numeric)
            if decimal_comma:
                integer, fraction = numeric.rsplit(",", 1)
                numeric = f"{integer}.{fraction}"
                normalized_decimal_comma = True

    if not MONEY_PATTERN.fullmatch(numeric):
        return "", "omitted_not_plain_decimal"
    try:
        amount = Decimal(numeric.replace(",", ""))
        if not amount.is_finite() or abs(amount) > Decimal("1000000000000"):
            return "", "omitted_out_of_range"
    except (InvalidOperation, ValueError):
        return "", "omitted_not_plain_decimal"

    if has_rp_prefix and normalized_grouping:
        status = "labeled_idr_currency_and_group_normalized"
    elif normalized_decimal_comma:
        status = "labeled_idr_decimal_comma_normalized"
    elif normalized_grouping:
        status = "labeled_idr_thousands_normalized"
    elif has_rp_prefix:
        status = "labeled_idr_currency_prefix_normalized"
    else:
        status = "labeled"
    return _format_amount(amount), status


def _cord_fields(ground_truth: dict[str, Any]) -> tuple[dict[str, str], dict[str, str]]:
    parsed = ground_truth.get("gt_parse")
    if not isinstance(parsed, dict):
        raise ValueError("CORD ground_truth lacks a gt_parse object")
    subtotal_group = parsed.get("sub_total", parsed.get("subtotal", {}))
    total_group = parsed.get("total", {})
    if not isinstance(subtotal_group, dict):
        subtotal_group = {}
    if not isinstance(total_group, dict):
        total_group = {}
    cells: dict[str, str] = {}
    statuses: dict[str, str] = {}
    for column, value in (
        ("subtotal", subtotal_group.get("subtotal_price")),
        ("tax", subtotal_group.get("tax_price")),
        ("total", total_group.get("total_price")),
    ):
        cells[column], statuses[column] = _money_cell(value)
    # CORD v2 does not label invoice/receipt number or date. Keep unavailable.
    cells["invoice_number"] = ""
    cells["date"] = ""
    statuses["invoice_number"] = "not_annotated_by_source"
    statuses["date"] = "not_annotated_by_source"
    return cells, statuses


def _source_split(source_split: str) -> dict[str, str]:
    if source_split not in SHARDS:
        raise ValueError("only the pinned validation and test shards are supported")
    return SHARDS[source_split]


def convert_record(record: dict[str, Any], source_split: str) -> tuple[dict[str, str], bytes, dict[str, str], int, tuple[int | None, int | None]]:
    """Convert one decoded Arrow row into a template-compatible annotation and PNG bytes."""
    shard = _source_split(source_split)
    image = record.get("image")
    ground_truth_raw = record.get("ground_truth")
    if not isinstance(image, dict) or not isinstance(image.get("bytes"), (bytes, bytearray)):
        raise ValueError("CORD row has no encoded image bytes")
    image_bytes = bytes(image["bytes"])
    if not image_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("CORD image payload is not PNG; refusing to relabel or re-encode it")
    try:
        ground_truth = json.loads(ground_truth_raw) if isinstance(ground_truth_raw, str) else ground_truth_raw
    except (TypeError, json.JSONDecodeError) as exc:
        raise ValueError("CORD ground_truth is not valid JSON") from exc
    if not isinstance(ground_truth, dict):
        raise ValueError("CORD ground_truth is not a JSON object")
    meta = ground_truth.get("meta")
    if not isinstance(meta, dict) or str(meta.get("split")) != shard["metadata_split"]:
        raise ValueError("CORD metadata split does not match its pinned shard")
    image_id = meta.get("image_id")
    if isinstance(image_id, bool) or image_id is None:
        raise ValueError("CORD meta.image_id is missing or invalid")
    image_id_text = str(image_id)
    if not SAFE_ID.fullmatch(image_id_text):
        raise ValueError("CORD meta.image_id is not safe for a local file name")
    document_id = f"cord-{source_split}-{image_id_text}"
    phase_split = shard["phase_split"]
    relative_file = f"images/{phase_split}/{document_id}.png"
    reference_text, token_count = assemble_reference_text(ground_truth)
    fields, statuses = _cord_fields(ground_truth)
    annotation = {
        "document_id": document_id,
        "file": relative_file,
        "document_origin": "real",
        "document_type": "receipt",
        "split": phase_split,
        "reference_text": reference_text,
        "invoice_number": fields["invoice_number"],
        "date": fields["date"],
        "subtotal": fields["subtotal"],
        "tax": fields["tax"],
        "total": fields["total"],
    }
    image_size = meta.get("image_size")
    if isinstance(image_size, dict) and isinstance(image_size.get("width"), int) and isinstance(image_size.get("height"), int):
        dimensions: tuple[int | None, int | None] = (image_size["width"], image_size["height"])
    else:
        dimensions = (None, None)
    return annotation, image_bytes, statuses, token_count, dimensions


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def convert_dataset(source_dir: str | Path, output_dir: str | Path) -> dict[str, Any]:
    source = Path(source_dir).expanduser().resolve(strict=True)
    output = Path(output_dir).expanduser().resolve(strict=False)
    if not source.is_dir():
        raise ValueError("--source-dir must be a directory containing the two pinned Parquet files")
    if _inside(source, PROJECT_ROOT) or _inside(output, PROJECT_ROOT):
        raise ValueError("source shards and converted documents must remain outside the project/checkpoint tree")
    if _inside(output, source) or _inside(source, output):
        raise ValueError("source Parquet shards and converted document output must use separate directories")
    if output.exists():
        raise FileExistsError("--output-dir must not already exist; choose a new external directory")

    shard_inputs: dict[str, Path] = {}
    shard_hashes: dict[str, str] = {}
    for source_split, spec in SHARDS.items():
        path = source / spec["filename"]
        if not path.is_file():
            raise FileNotFoundError(f"required pinned CORD shard is missing: {spec['filename']}")
        actual = _sha256(path)
        if actual != spec["sha256"]:
            raise ValueError(f"SHA-256 mismatch for pinned CORD shard {spec['filename']}")
        shard_inputs[source_split] = path
        shard_hashes[source_split] = actual

    output.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=f".{output.name}.staging-", dir=output.parent))
    rows: list[dict[str, str]] = []
    split_stats: dict[str, dict[str, Any]] = {}
    seen_ids: set[str] = set()
    try:
        for source_split, spec in SHARDS.items():
            parquet = pq.ParquetFile(shard_inputs[source_split])
            if not {"image", "ground_truth"}.issubset(set(parquet.schema_arrow.names)):
                raise ValueError(f"unexpected schema in {spec['filename']}")
            fields_stats = {field: Counter() for field in FIELD_NAMES}
            stats: dict[str, Any] = {
                "document_count": 0,
                "reference_text_complete_documents": 0,
                "reference_word_annotations": 0,
                "field_annotations": fields_stats,
                "image_dimensions_px": {"width_min": None, "width_max": None, "height_min": None, "height_max": None},
            }
            for batch in parquet.iter_batches(batch_size=12, columns=["image", "ground_truth"]):
                for record in batch.to_pylist():
                    annotation, image_bytes, statuses, token_count, dimensions = convert_record(record, source_split)
                    if annotation["document_id"] in seen_ids:
                        raise ValueError("duplicate CORD image ID across selected splits")
                    seen_ids.add(annotation["document_id"])
                    target = stage / annotation["file"]
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(image_bytes)
                    rows.append(annotation)
                    stats["document_count"] += 1
                    stats["reference_text_complete_documents"] += 1
                    stats["reference_word_annotations"] += token_count
                    for field, status in statuses.items():
                        fields_stats[field][status] += 1
                    width, height = dimensions
                    if width is not None and height is not None:
                        dims = stats["image_dimensions_px"]
                        dims["width_min"] = width if dims["width_min"] is None else min(width, dims["width_min"])
                        dims["width_max"] = width if dims["width_max"] is None else max(width, dims["width_max"])
                        dims["height_min"] = height if dims["height_min"] is None else min(height, dims["height_min"])
                        dims["height_max"] = height if dims["height_max"] is None else max(height, dims["height_max"])
            if stats["document_count"] != EXPECTED_ROWS_PER_SHARD:
                raise ValueError(f"unexpected document count in {spec['filename']}; expected {EXPECTED_ROWS_PER_SHARD}")
            stats["field_annotations"] = {
                field: {
                    **dict(counts),
                    "usable_labeled": sum(count for status, count in counts.items() if status.startswith("labeled")),
                }
                for field, counts in fields_stats.items()
            }
            split_stats[spec["phase_split"]] = stats

        rows.sort(key=lambda row: (row["split"], row["document_id"]))
        annotations_path = stage / "annotations.csv"
        with annotations_path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=CSV_COLUMNS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)

        summary = {
            "schema_version": "phase9e2-cord-v2-import-v2",
            "dataset_id": DATASET_ID,
            "dataset_revision": DATASET_REVISION,
            "license": "CC BY 4.0",
            "split_policy": {"validation": "development", "test": "final", "training_shards_downloaded": False},
            "document_count": len(rows),
            "split_counts": {key: split_stats[key]["document_count"] for key in ("development", "final")},
            "source_shard_sha256": shard_hashes,
            "split_details": split_stats,
            "conversion": {
                "images": "PNG bytes copied unchanged from Parquet image.bytes",
                "reference_text": "valid_line text tokens grouped by row_id and ordered by geometry top-to-bottom, left-to-right; tokens joined with spaces and rows with newlines",
                "money_policy": "Existing Phase 9E.1 plain-decimal formats plus source-specific Indonesian Rupiah normalization: Rp prefix removal, 3-digit period thousands groups, and unambiguous 1-2 digit comma decimals; ambiguous/non-numeric values remain unavailable",
                "invoice_number_and_date": "unavailable; not labeled by CORD v2",
                "network_access_used": False,
                "raw_documents_uploaded": False,
                "local_ids_or_paths_serialized_in_summary": False,
            },
        }
        (stage / "cord_v2_import_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        stage.rename(output)
        return summary
    except Exception:
        shutil.rmtree(stage, ignore_errors=True)
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, required=True, help="External directory containing the pinned validation and test Parquet shards")
    parser.add_argument("--output-dir", type=Path, required=True, help="New external directory for local receipt images, CSV annotations, and metadata-only summary")
    args = parser.parse_args(argv)
    try:
        summary = convert_dataset(args.source_dir, args.output_dir)
    except Exception as exc:
        print(json.dumps({"status": "conversion_failed", "error_type": type(exc).__name__, "message": str(exc)}, indent=2))
        return 2
    print(json.dumps({"status": "converted", "output_dir": str(Path(args.output_dir).resolve()), "document_count": summary["document_count"], "split_counts": summary["split_counts"], "summary_file": "cord_v2_import_summary.json"}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
