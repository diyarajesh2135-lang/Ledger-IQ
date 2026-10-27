"""Authorized SROIE input adapter and controlled, clearly synthetic fixtures."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np


@dataclass
class OCRBenchmarkSample:
    sample_id: str
    image: np.ndarray
    ground_truth_text: str
    ground_truth_fields: dict[str, Any]
    source_kind: str
    condition: str
    source_reference: str | None = None


def _find_case_insensitive(parent: Path, names: tuple[str, ...]) -> Path | None:
    if not parent.is_dir():
        return None
    wanted = {name.casefold() for name in names}
    for child in parent.iterdir():
        if child.is_dir() and child.name.casefold() in wanted:
            return child
    return None


def _sroie_dirs(root: Path, split: str) -> tuple[Path, Path, Path]:
    candidates = [root / split, root]
    split_root = next((candidate for candidate in candidates if _find_case_insensitive(candidate, ("images", "imgs"))), None)
    if split_root is None:
        raise FileNotFoundError(f"Could not find an images directory under {root} or {root / split}")
    images = _find_case_insensitive(split_root, ("images", "imgs"))
    boxes = _find_case_insensitive(split_root, ("box", "boxes", "ocr", "annotations"))
    entities = _find_case_insensitive(split_root, ("entities", "entity", "kie", "key_information"))
    if images is None or boxes is None or entities is None:
        raise FileNotFoundError(
            "Expected SROIE images/, box/ (OCR transcripts), and entities/ (key-field JSON) directories; "
            "inspect authorized archive layout before mapping it. No data download is attempted."
        )
    return images, boxes, entities


def _read_sroie_box_text(path: Path) -> str:
    transcripts = []
    for raw_line in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        parts = line.split(",", 8)
        if len(parts) < 9:
            raise ValueError(f"Malformed SROIE OCR box row in {path.name}: expected 8 coordinates and transcript")
        try:
            [float(part.strip()) for part in parts[:8]]
        except ValueError as exc:
            raise ValueError(f"Non-numeric OCR box coordinate in {path.name}") from exc
        transcript = parts[8].strip().strip('"')
        if transcript:
            transcripts.append(transcript)
    return " ".join(transcripts)


def load_sroie_samples(root: str | Path, split: str = "trainval", limit: int | None = None) -> list[OCRBenchmarkSample]:
    """Read user-acquired SROIE files. Registration/access is the user's responsibility."""
    root = Path(root)
    images_dir, boxes_dir, entities_dir = _sroie_dirs(root, split)
    paths = sorted(path for path in images_dir.iterdir() if path.suffix.lower() in {".jpg", ".jpeg", ".png", ".tif", ".tiff"})
    if limit is not None:
        paths = paths[:max(0, limit)]
    samples = []
    skipped = []
    for image_path in paths:
        box_path = next((boxes_dir / f"{image_path.stem}{suffix}" for suffix in (".txt", ".csv") if (boxes_dir / f"{image_path.stem}{suffix}").is_file()), None)
        entity_path = next((entities_dir / f"{image_path.stem}{suffix}" for suffix in (".txt", ".json") if (entities_dir / f"{image_path.stem}{suffix}").is_file()), None)
        if box_path is None or entity_path is None:
            skipped.append(image_path.name)
            continue
        encoded = np.fromfile(str(image_path), dtype=np.uint8)
        image = cv2.imdecode(encoded, cv2.IMREAD_COLOR)
        if image is None or image.size == 0:
            raise ValueError(f"Unreadable SROIE image: {image_path}")
        entity = json.loads(entity_path.read_text(encoding="utf-8-sig"))
        fields = {
            "vendor": entity.get("company"),
            "invoice_date": entity.get("date"),
            "total_amount": entity.get("total"),
        }
        # Include other available key information for provenance, but field
        # metrics are limited to fields predicted by this experiment.
        for optional in ("address",):
            if entity.get(optional) is not None:
                fields[optional] = entity[optional]
        samples.append(OCRBenchmarkSample(
            sample_id=image_path.stem,
            image=image,
            ground_truth_text=_read_sroie_box_text(box_path),
            ground_truth_fields=fields,
            source_kind="sroie_authorized_annotated",
            condition=f"official SROIE {split}; source annotations paired by identical filename stem",
            source_reference=str(image_path.relative_to(root)),
        ))
    if skipped:
        examples = ", ".join(skipped[:5])
        raise ValueError(f"{len(skipped)} selected SROIE image(s) lacked paired OCR/entity annotations; examples: {examples}")
    if not samples:
        raise ValueError(f"No paired, annotated SROIE samples found under {root}; skipped {len(skipped)} images")
    return samples


def _rotate_expanded(image: np.ndarray, angle: float) -> np.ndarray:
    h, w = image.shape[:2]
    matrix = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    c, s = abs(matrix[0, 0]), abs(matrix[0, 1])
    nw, nh = int(h * s + w * c), int(h * c + w * s)
    matrix[0, 2] += nw / 2 - w / 2
    matrix[1, 2] += nh / 2 - h / 2
    return cv2.warpAffine(image, matrix, (nw, nh), flags=cv2.INTER_CUBIC, borderValue=(255, 255, 255))


def existing_project_fixture_sample() -> OCRBenchmarkSample:
    """Recreate the deterministic invoice integration-test smoke image verbatim."""
    image = np.full((600, 900, 3), 255, dtype=np.uint8)
    lines = (
        "ABC Technologies",
        "Invoice No: INV-28491",
        "Subtotal: 40000",
        "Grand Total: 47200",
    )
    for index, text in enumerate(lines):
        cv2.putText(image, text, (30, 80 + index * 100), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (0, 0, 0), 2)
    return OCRBenchmarkSample(
        sample_id="phase3_existing_integration_fixture",
        image=image,
        ground_truth_text="\n".join(lines),
        ground_truth_fields={"vendor": "ABC Technologies", "invoice_number": "INV-28491", "subtotal": "40000", "total_amount": "47200"},
        source_kind="existing_project_synthetic_fixture",
        condition="same 600x900 OpenCV text-rendering recipe as test_invoice_ocr_integration.py; synthetic smoke image, not scanned invoice data",
    )


def synthetic_degradation_samples(seed: int = 42) -> list[OCRBenchmarkSample]:
    """Create deterministic degradation variants; not a real invoice corpus."""
    height, width = 1200, 1600
    clean = np.full((height, width, 3), 255, dtype=np.uint8)
    lines = (
        "ACME FINANCE LIMITED",
        "INVOICE NO: INV-2026-041",
        "INVOICE DATE: 14/10/2026",
        "SUBTOTAL: INR 1,250.50",
        "CGST: INR 112.55",
        "SGST: INR 112.55",
        "GRAND TOTAL: INR 1,475.60",
    )
    for index, text in enumerate(lines):
        cv2.putText(clean, text, (70, 150 + index * 135), cv2.FONT_HERSHEY_SIMPLEX, 1.35, (0, 0, 0), 3, cv2.LINE_AA)
    rng = np.random.default_rng(seed)
    variants: dict[str, np.ndarray] = {"clean_synthetic": clean.copy()}
    variants["blurred_synthetic"] = cv2.GaussianBlur(clean, (9, 9), 2.0)
    variants["low_contrast_synthetic"] = cv2.convertScaleAbs(clean, alpha=.34, beta=165)
    variants["skewed_3deg_synthetic"] = _rotate_expanded(clean, 3.0)
    gradient = np.linspace(.55, 1.0, width, dtype=np.float32)[None, :, None]
    variants["uneven_illumination_synthetic"] = np.clip(clean.astype(np.float32) * gradient, 0, 255).astype(np.uint8)
    variants["low_resolution_synthetic"] = cv2.resize(clean, (400, 300), interpolation=cv2.INTER_AREA)
    noisy = clean.astype(np.float32) + rng.normal(0.0, 17.0, clean.shape).astype(np.float32)
    variants["noise_synthetic"] = np.clip(noisy, 0, 255).astype(np.uint8)
    faint = clean.copy()
    for y in (150 + 3 * 135 - 55, 150 + 6 * 135 - 55):
        band = faint[y:y + 90].astype(np.float32)
        faint[y:y + 90] = np.clip(band * .42 + 255 * .58, 0, 255).astype(np.uint8)
    variants["faint_decimal_synthetic"] = faint

    fields = {
        "vendor": "ACME FINANCE LIMITED",
        "invoice_number": "INV-2026-041",
        "invoice_date": "2026-10-14",
        "subtotal": "1250.50",
        "cgst": "112.55",
        "sgst": "112.55",
        "total_amount": "1475.60",
        "currency": "INR",
    }
    return [OCRBenchmarkSample(
        sample_id=name,
        image=image,
        ground_truth_text="\n".join(lines),
        ground_truth_fields=fields,
        source_kind="controlled_synthetic_degradation",
        condition=name.removesuffix("_synthetic"),
    ) for name, image in variants.items()]
