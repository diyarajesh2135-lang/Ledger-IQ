"""SROIE benchmark preparation metadata; no restricted data is downloaded here."""
from pathlib import Path
from ..schemas import DatasetManifest

SROIE_URL = "https://rrc.cvc.uab.es/?ch=13"


def manifest() -> DatasetManifest:
    return DatasetManifest(
        dataset_name="ICDAR 2019 SROIE",
        source_url=SROIE_URL,
        retrieval_date=None,
        license_or_access="Challenge portal access and applicable challenge/data terms must be reviewed before acquisition; not bundled.",
        source_files=["receipt images", "text annotations", "key information annotations"],
        expected_columns=["image", "ocr_text", "key_information", "total"],
        verified_row_count=None,
        verified_column_count=None,
        target_labels={"ocr_text": "ground-truth receipt text", "key_information": "annotated receipt fields", "total": "receipt total"},
        preprocessing_operations=["Document image provenance and split must be recorded after permitted acquisition.", "Apply one documented text-normalization policy before CER/WER."],
        excluded_records={}, duplicate_statistics={}, missing_value_statistics={},
        split_strategy="Use the official challenge split when available; do not create a random split without documenting leakage risk.",
        random_seed=None,
        evaluation_metrics=["CER", "WER", "field exact-match accuracy", "receipt total extraction accuracy", "processing latency", "failure rate"],
        known_limitations=["SROIE was designed for receipts, not necessarily all invoice formats.", "No SROIE files were acquired in Phase 9A.", "OCR algorithms are out of scope for this phase."],
        status="not_acquired",
        notes=["The official page describes two tasks: receipt OCR and key information extraction."],
    )
