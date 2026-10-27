from __future__ import annotations

import json
import pytest

pytest.importorskip("pyarrow")

from experiments.ocr_phase9e2.convert_cord_v2 import (
    _cord_fields,
    _money_cell,
    assemble_reference_text,
    convert_record,
)


def _word(text, row, x, y):
    return {
        "text": text,
        "row_id": row,
        "quad": {"x1": x, "y1": y, "x2": x + 10, "y2": y, "x3": x + 10, "y3": y + 5, "x4": x, "y4": y + 5},
    }


def test_reference_text_is_reassembled_in_geometry_and_row_order():
    truth = {
        "valid_line": [
            {"words": [_word("right", 2, 20, 20), _word("left", 2, 0, 20)]},
            {"words": [_word("bottom", 3, 0, 40), _word("top", 1, 0, 5)]},
        ]
    }
    text, count = assemble_reference_text(truth)
    assert text == "top\nleft right\nbottom"
    assert count == 4


def test_reference_text_rejects_missing_or_malformed_labels():
    for truth in ({}, {"valid_line": [{"words": [{"text": None}]}]}, {"valid_line": []}):
        try:
            assemble_reference_text(truth)
        except ValueError:
            pass
        else:
            raise AssertionError("malformed or empty CORD transcription must fail closed")


def test_money_import_accepts_plain_and_indonesian_unambiguous_amounts():
    assert _money_cell("1,234.50") == ("1234.50", "labeled")
    assert _money_cell("0") == ("0", "labeled")
    assert _money_cell("43.636") == ("43636", "labeled_idr_thousands_normalized")
    assert _money_cell("Rp 0.000") == ("0", "labeled_idr_currency_and_group_normalized")
    assert _money_cell("1.234,50") == ("1234.50", "labeled_idr_decimal_comma_normalized")
    assert _money_cell("12,5") == ("12.5", "labeled_idr_decimal_comma_normalized")


def test_ambiguous_or_invalid_monetary_annotations_remain_unavailable():
    assert _money_cell(None) == ("", "missing")
    assert _money_cell(["12.00"]) == ("", "omitted_non_string_label")
    assert _money_cell("12,345.678") == ("", "omitted_not_plain_decimal")
    assert _money_cell("1,000,000,000,001") == ("", "omitted_out_of_range")
    assert _money_cell("Rp amount") == ("", "omitted_not_plain_decimal")


def test_cord_field_mapping_leaves_unannotated_invoice_number_and_date_blank():
    truth = {
        "gt_parse": {
            "sub_total": {"subtotal_price": "12,000", "tax_price": "0"},
            "total": {"total_price": "12,000"},
        }
    }
    cells, statuses = _cord_fields(truth)
    assert cells == {
        "subtotal": "12000",
        "tax": "0",
        "total": "12000",
        "invoice_number": "",
        "date": "",
    }
    assert statuses["invoice_number"] == statuses["date"] == "not_annotated_by_source"


def test_invalid_or_multivalued_financial_annotation_is_unavailable_not_guessed():
    truth = {
        "gt_parse": {
            "sub_total": {"subtotal_price": ["10", "2"], "tax_price": "ambiguous"},
            "total": {"total_price": "15.00"},
        }
    }
    cells, statuses = _cord_fields(truth)
    assert cells["subtotal"] == ""
    assert cells["tax"] == ""
    assert cells["total"] == "15"
    assert statuses["subtotal"] == "omitted_non_string_label"
    assert statuses["tax"] == "omitted_not_plain_decimal"


def test_record_conversion_preserves_png_and_applies_real_receipt_split_mapping():
    png = b"\x89PNG\r\n\x1a\nsynthetic-test-bytes"
    truth = {
        "meta": {"image_id": 17, "split": "test", "image_size": {"width": 400, "height": 800}},
        "valid_line": [{"words": [_word("receipt", 0, 0, 0)]}],
        "gt_parse": {"total": {"total_price": "5.00"}},
    }
    row, image_bytes, statuses, token_count, dimensions = convert_record(
        {"image": {"bytes": png, "path": "ignored.png"}, "ground_truth": json.dumps(truth)},
        "test",
    )
    assert image_bytes == png
    assert row["document_id"] == "cord-test-17"
    assert row["file"] == "images/final/cord-test-17.png"
    assert row["document_origin"] == "real"
    assert row["document_type"] == "receipt"
    assert row["split"] == "final"
    assert row["reference_text"] == "receipt"
    assert row["total"] == "5"
    assert row["invoice_number"] == row["date"] == ""
    assert statuses["total"] == "labeled"
    assert token_count == 1
    assert dimensions == (400, 800)
