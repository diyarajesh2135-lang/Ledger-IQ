import json
from pathlib import Path

from experiments.ocr_phase9e3.indian_annotation_validator import FIELD_NAMES, validate_indian_annotations


def _unavailable_field():
    return {
        "status": "unavailable",
        "raw_value": None,
        "normalized_value": None,
        "evidence": [],
        "annotator_confirmed_absence": False,
        "reviewer_status": "unreviewed",
    }


def _record(file_name="fixture.png", document_id="fixture-001"):
    fields = {name: _unavailable_field() for name in FIELD_NAMES if name != "line_items"}
    fields["line_items"] = []
    return {
        "schema_version": "phase9e3-india-annotation-v1",
        "document_id": document_id,
        "file": file_name,
        "document_type": "tax_invoice",
        "split": "unassigned",
        "language_or_script": "en",
        "currency": "INR",
        "provenance": {
            "source_kind": "synthetic_fixture",
            "authorization_status": "authorized",
            "authorization_reference": "test-only-fixture",
            "dataset_or_owner": "synthetic test fixture",
            "license_or_permission_terms": "not a real document",
            "dataset_revision": "fixture-v1",
            "acquired_date": "2026-10-15",
            "retention_or_deletion_note": "test only",
        },
        "reference_text": {"status": "unavailable", "text": None, "adjudicated": False},
        "fields": fields,
    }


def _write_dataset(tmp_path: Path, records):
    data_root = tmp_path / "private_data"
    data_root.mkdir()
    (data_root / "fixture.png").write_bytes(b"synthetic fixture bytes; validation only")
    annotation_file = tmp_path / "annotations.jsonl"
    annotation_file.write_text("".join(json.dumps(record) + "\n" for record in records), encoding="utf-8")
    return data_root, annotation_file


def test_valid_authorized_synthetic_fixture_is_accepted_without_serializing_ids(tmp_path):
    data_root, annotation_file = _write_dataset(tmp_path, [_record()])
    result = validate_indian_annotations(data_root, annotation_file)
    assert result["valid"] is True
    assert result["document_count"] == 1
    assert result["network_access_used"] is False
    assert result["private_ids_or_paths_serialized"] is False
    assert "fixture-001" not in json.dumps(result)
    assert "fixture.png" not in json.dumps(result)


def test_duplicate_document_ids_are_rejected(tmp_path):
    data_root, annotation_file = _write_dataset(tmp_path, [_record(), _record()])
    result = validate_indian_annotations(data_root, annotation_file)
    assert result["valid"] is False
    assert any("duplicate document_id" in error for error in result["errors"])


def test_pending_authorization_is_rejected(tmp_path):
    item = _record()
    item["provenance"]["authorization_status"] = "pending_verification"
    data_root, annotation_file = _write_dataset(tmp_path, [item])
    result = validate_indian_annotations(data_root, annotation_file)
    assert result["valid"] is False
    assert any("not explicitly authorized" in error for error in result["errors"])


def test_unsafe_missing_or_unsupported_file_is_rejected(tmp_path):
    item = _record(file_name="../outside.png")
    data_root, annotation_file = _write_dataset(tmp_path, [item])
    result = validate_indian_annotations(data_root, annotation_file)
    assert result["valid"] is False
    assert any("unsafe, missing, or unsupported" in error for error in result["errors"])


def test_ambiguous_ocr_money_is_not_accepted_as_an_available_annotation(tmp_path):
    item = _record()
    item["fields"]["cgst"] = {
        "status": "available", "raw_value": "₹ 1,OOO.00", "normalized_value": "1000.00",
        "evidence": [{"page_number": 1, "bounding_box_normalized": [0.1, 0.2, 0.3, 0.4]}],
        "annotator_confirmed_absence": False, "reviewer_status": "unreviewed",
    }
    data_root, annotation_file = _write_dataset(tmp_path, [item])
    result = validate_indian_annotations(data_root, annotation_file)
    assert result["valid"] is False
    assert any("unparseable raw value" in error for error in result["errors"])


def test_available_indian_grouped_amount_is_validated_against_normalized_value(tmp_path):
    item = _record()
    item["fields"]["total_amount"] = {
        "status": "available", "raw_value": "₹ 1,00,000.00", "normalized_value": "100000.00",
        "evidence": [{"page_number": 1, "bounding_box_normalized": [0.1, 0.2, 0.3, 0.4]}],
        "annotator_confirmed_absence": False, "reviewer_status": "reviewed",
    }
    data_root, annotation_file = _write_dataset(tmp_path, [item])
    result = validate_indian_annotations(data_root, annotation_file)
    assert result["valid"] is True


def test_not_present_requires_reviewed_human_confirmation(tmp_path):
    item = _record()
    item["fields"]["igst"] = {
        "status": "not_present", "raw_value": None, "normalized_value": None, "evidence": [],
        "annotator_confirmed_absence": False, "reviewer_status": "unreviewed",
    }
    data_root, annotation_file = _write_dataset(tmp_path, [item])
    result = validate_indian_annotations(data_root, annotation_file)
    assert result["valid"] is False
    assert any("not_present field igst" in error for error in result["errors"])


def test_validator_refuses_data_or_annotations_inside_checkpoint(tmp_path):
    project_root = Path(__file__).resolve().parents[3]
    result = validate_indian_annotations(project_root, project_root / "annotations.jsonl")
    assert result["valid"] is False
    assert any("outside the project/checkpoint tree" in error for error in result["errors"])
