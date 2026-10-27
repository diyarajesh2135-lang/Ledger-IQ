"""Invoice workflow without mocks: generated digital PDFs are read from their real text layer
(pypdf, no OCR model), then extracted, scored, validated, checked for duplicates, corrected and
re-validated through the API. Image OCR itself is covered by the opt-in real-PaddleOCR test."""
import io
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.api.routes import invoices
from app.gst.recon import gstin_checksum
from app.models.invoice_schemas import InvoiceData, OCRResult, OCRToken
from app.services import invoice_store
from app.services.invoice_duplicate_service import detect_duplicate, normalise_invoice_number
from app.services.invoice_extraction_service import extract_invoice
from app.services.invoice_validation_service import validate_invoice
from helpers import auth_headers

SUPPLIER = "27AAPFU0939F1Z" + gstin_checksum("27AAPFU0939F1Z")
BUYER = "27AABCU9603R1Z" + gstin_checksum("27AABCU9603R1Z")
OTHER_STATE_BUYER = "29AABCU9603R1Z" + gstin_checksum("29AABCU9603R1Z")


def _pdf(lines):
    from reportlab.pdfgen import canvas
    buffer = io.BytesIO()
    c = canvas.Canvas(buffer)
    y = 800
    for line in lines:
        c.drawString(50, y, line)
        y -= 18
    c.showPage()
    c.save()
    return buffer.getvalue()


def _invoice_lines(number="SV/2025/0042", total="1,18,000.00"):
    return ["Shree Vinayak Traders", f"GSTIN: {SUPPLIER}", f"Invoice No: {number}", "Invoice Date: 05/04/2025", "Due Date: 05/05/2025",
            "Bill To: Acme Traders", f"GSTIN: {BUYER}", "Office chairs 10 5,000.00 50,000.00", "Steel cabinets 5 10,000.00 50,000.00",
            "Taxable Value: 1,00,000.00", "CGST @ 9%: 9,000.00", "SGST @ 9%: 9,000.00", f"Grand Total: {total}"]


@pytest.fixture
def api(settings):
    from app.main import app
    org = f"org-inv-{id(settings) % 100000}-{date.today().isoformat()}"
    return TestClient(app, headers=auth_headers(settings, organization_id=org + "-a")), TestClient(app, headers=auth_headers(settings, organization_id=org + "-b"))


# ---------------------------------------------------------------------------
# extraction and confidence
# ---------------------------------------------------------------------------

def test_extraction_reads_supplier_buyer_dates_taxes_and_line_items():
    inv = extract_invoice([OCRResult(text="\n".join(_invoice_lines()), engine="pdf_text_layer")], "i1")
    assert (inv.vendor, inv.invoice_number, inv.gstin, inv.buyer_gstin) == ("Shree Vinayak Traders", "SV/2025/0042", SUPPLIER, BUYER)
    assert (inv.invoice_date, inv.due_date) == (date(2025, 4, 5), date(2025, 5, 5))
    assert (inv.subtotal, inv.cgst, inv.sgst, inv.total_tax, inv.total_amount) == (100000.0, 9000.0, 9000.0, 18000.0, 118000.0)
    assert [(li.description, li.quantity, li.amount) for li in inv.line_items] == [("Office chairs", 10, 50000.0), ("Steel cabinets", 5, 50000.0)]
    assert inv.field_confidence["total_tax"].verification_status == "DERIVED"


def test_confidence_reflects_evidence_and_missing_is_distinct_from_low():
    inv = extract_invoice([OCRResult(text="\n".join(_invoice_lines()), engine="pdf_text_layer")], "i1")
    fc = inv.field_confidence
    assert fc["gstin"].confidence > fc["vendor"].confidence  # check-digit-valid label vs position heuristic
    assert fc["total_amount"].confidence >= 0.9 and any("total holds" in r for r in fc["total_amount"].reasons)
    assert fc["igst"].value is None and fc["igst"].confidence == 0 and fc["igst"].verification_status == "MISSING"
    assert all(0 <= f.confidence <= 1 and f.reasons for f in fc.values())
    assert len({f.confidence for f in fc.values() if f.value is not None}) > 1  # no more constant confidence


def test_ocr_token_confidence_lowers_field_confidence():
    text = "Shree Vinayak Traders\nInvoice No: SV-1\nGrand Total: 500"
    clear = extract_invoice([OCRResult(text=text, tokens=[OCRToken(text=t, confidence=0.99) for t in text.split("\n")])], "a")
    blurry = extract_invoice([OCRResult(text=text, tokens=[OCRToken(text=t, confidence=0.55) for t in text.split("\n")])], "b")
    assert blurry.field_confidence["invoice_number"].confidence < clear.field_confidence["invoice_number"].confidence
    assert any("OCR recognition confidence" in r for r in blurry.field_confidence["invoice_number"].reasons)


def test_invalid_gstin_and_conflicting_totals_are_flagged():
    bad_gstin = SUPPLIER[:-1] + ("A" if SUPPLIER[-1] != "A" else "B")
    text = f"Vendor Ltd\nGSTIN: {bad_gstin}\nInvoice No: X-1\nTotal Amount: 1,000.00\nGrand Total: 1,200.00"
    inv = extract_invoice([OCRResult(text=text)], "c")
    assert inv.field_confidence["gstin"].verification_status == "INVALID_FORMAT"
    assert inv.field_confidence["total_amount"].verification_status == "CONFLICT"
    codes = {i.code for i in validate_invoice(inv).issues}
    assert {"V-GSTIN", "V-CONFLICT"} <= codes


def test_noisy_ocr_text_degrades_gracefully_instead_of_inventing_values():
    # Typical OCR confusions: l/I, O/0, missing colon, broken label.
    text = "SHREE VINAYAK TRADERS\nlnvoice N0 SV-0042\nDate 05/04/2O25\nTota1 1,18,000"
    inv = extract_invoice([OCRResult(text=text)], "n")
    exact = extract_invoice([OCRResult(text="Invoice No: SV-0042\nTotal Amount: 1,18,000")], "e")
    # Misread labels are still recognised, but with lower confidence and a stated reason.
    assert inv.invoice_number == "SV-0042" and inv.total_amount == 118000.0
    for field in ("invoice_number", "total_amount"):
        assert inv.field_confidence[field].confidence < exact.field_confidence[field].confidence
        assert any("OCR-tolerant" in r for r in inv.field_confidence[field].reasons)
    assert inv.invoice_date is None  # "2O25" is not a date; it is not guessed
    assert "V-REQ-INVOICE_DATE" in {i.code for i in validate_invoice(inv).issues}


# ---------------------------------------------------------------------------
# validation
# ---------------------------------------------------------------------------

def _data(**kw):
    base = dict(invoice_id="v", vendor="V", invoice_number="1", invoice_date="2025-04-05", subtotal=100, cgst=9, sgst=9, total_tax=18, total_amount=118, raw_text="x")
    base.update(kw)
    return InvoiceData(**base)


@pytest.mark.parametrize("overrides,code,severity", [
    ({"due_date": "2025-04-01"}, "V-DATE-DUE", "ERROR"),
    ({"igst": 18, "cgst": 9, "sgst": 9, "total_tax": 36, "total_amount": 136}, "V-TAX-MIXED", "WARNING"),
    ({"sgst": None, "total_tax": 9, "total_amount": 109}, "V-TAX-PAIR", "WARNING"),
    ({"gstin": SUPPLIER, "buyer_gstin": OTHER_STATE_BUYER}, "V-TAX-STATE", "WARNING"),
    ({"total_amount": float("inf")}, "V-NUM-NONFINITE", "ERROR"),
    ({"raw_text": ""}, "V-TEXT-EMPTY", "ERROR"),
    ({"line_items": [{"description": "a", "amount": 60}]}, "V-LINES", "WARNING"),
])
def test_structured_validation_findings(overrides, code, severity):
    issues = {i.code: i for i in validate_invoice(_data(**overrides)).issues}
    assert code in issues and issues[code].severity.value == severity and issues[code].message


def test_consistent_invoice_passes_but_is_not_called_compliant():
    result = validate_invoice(_data(gstin=SUPPLIER, buyer_gstin=BUYER))
    assert result.status.value == "PASS" and "not establish GST compliance" in result.checks["note"]


# ---------------------------------------------------------------------------
# duplicates
# ---------------------------------------------------------------------------

def test_invoice_numbers_are_normalised():
    assert normalise_invoice_number("INV/0042") == normalise_invoice_number("inv-42") == normalise_invoice_number("INV 42")


def test_equal_amount_alone_is_not_a_duplicate_and_different_gstins_are_different_suppliers():
    assert detect_duplicate(_data(), [_data(invoice_id="o", vendor="Other Co", invoice_number="77", invoice_date="2025-06-01", raw_text="zzz")]).status == "NOT_DUPLICATE"
    assert detect_duplicate(_data(gstin=SUPPLIER), [_data(invoice_id="o", gstin=OTHER_STATE_BUYER)]).status == "NOT_DUPLICATE"


def test_status_and_explanation_come_from_the_best_candidate():
    best = _data(invoice_id="best")
    weak = _data(invoice_id="weak", vendor="Unrelated", invoice_number="999", total_amount=1, invoice_date="2024-01-01", raw_text="q")
    result = detect_duplicate(_data(), [best, weak])  # the weak candidate is last
    assert result.matched_invoice_id == "best" and result.status == "POSSIBLE_DUPLICATE"


# ---------------------------------------------------------------------------
# API: upload (real PDF text layer) → review → correct → duplicates
# ---------------------------------------------------------------------------

def test_digital_pdf_upload_review_correct_and_duplicates(api, settings):
    a, b = api
    pdf = _pdf(_invoice_lines())
    up = a.post("/api/v1/invoices/upload", files={"file": ("sv-42.pdf", pdf, "application/pdf")})
    assert up.status_code == 201, up.text
    body = up.json()
    assert body["text_source"] == "pdf_text_layer" and body["status"] == "VALIDATED" and body["duplicate"]["status"] == "NO_MATCH"
    inv_id = body["invoice_id"]
    detail = a.get(f"/api/v1/invoices/{inv_id}").json()
    assert detail["extracted"]["invoice_number"] == "SV/2025/0042" and detail["extracted"]["total_amount"] == 118000
    assert detail["file_sha256"] and invoice_store.original_path(inv_id, ".pdf", settings).exists()

    # The same file again is an exact duplicate; a re-typed copy with the same supplier GSTIN and number is a likely one.
    again = a.post("/api/v1/invoices/upload", files={"file": ("copy.pdf", pdf, "application/pdf")}).json()
    assert again["duplicate"]["status"] == "EXACT_DUPLICATE" and again["duplicate"]["matched_invoice_id"] == inv_id
    retyped = a.post("/api/v1/invoices/upload", files={"file": ("retyped.pdf", _pdf(_invoice_lines(number="SV-2025-42")), "application/pdf")}).json()
    assert retyped["duplicate"]["status"] == "POSSIBLE_DUPLICATE" and "same supplier GSTIN" in retyped["duplicate"]["explanation"]

    # Another organisation cannot see, correct, or be matched against it.
    assert b.get(f"/api/v1/invoices/{inv_id}").status_code == 404
    assert b.patch(f"/api/v1/invoices/{inv_id}", json={"fields": {"total_amount": 1}}).status_code == 404
    assert b.post("/api/v1/invoices/upload", files={"file": ("sv-42.pdf", pdf, "application/pdf")}).json()["duplicate"]["status"] == "NO_MATCH"

    # A wrong correction is caught by re-validation; the original value is kept as provenance.
    wrong = a.patch(f"/api/v1/invoices/{inv_id}", json={"fields": {"total_amount": "1,20,000"}})
    assert wrong.status_code == 200, wrong.text
    w = wrong.json()
    assert w["status"] == "NEEDS_REVIEW" and any(i["code"] == "V-TOTAL" for i in w["validation"]["issues"])
    f = w["extracted"]["field_confidence"]["total_amount"]
    assert (f["value"], f["original_value"], f["verification_status"]) == (120000.0, 118000.0, "CORRECTED")

    fixed = a.patch(f"/api/v1/invoices/{inv_id}", json={"fields": {"total_amount": 118000}, "confirm": True, "note": "checked against PDF"}).json()
    assert fixed["status"] == "REVIEWED" and fixed["validation"]["status"] == "PASS" and fixed["reviewed_by"]
    assert fixed["extracted"]["field_confidence"]["total_amount"]["original_value"] == 118000.0
    assert len(fixed["history"]) == 2 and fixed["history"][-1]["confirmed"] is True
    # Persisted: a fresh read returns the reviewed state.
    assert a.get(f"/api/v1/invoices/{inv_id}").json()["status"] == "REVIEWED"


def test_corrections_are_validated_and_permissioned(api, settings):
    a, _ = api
    inv_id = a.post("/api/v1/invoices/upload", files={"file": ("x.pdf", _pdf(_invoice_lines(number="PERM-1")), "application/pdf")}).json()["invoice_id"]
    assert a.patch(f"/api/v1/invoices/{inv_id}", json={"fields": {"invoice_date": "not a date"}}).status_code == 422
    assert a.patch(f"/api/v1/invoices/{inv_id}", json={"fields": {"organization_id": "evil"}}).status_code == 422
    org = a.get("/api/v1/auth/me").json()["organization_id"]
    auditor = TestClient(a.app, headers=auth_headers(settings, organization_id=org, role="CA_AUDITOR"))
    assert auditor.get(f"/api/v1/invoices/{inv_id}").status_code == 200
    assert auditor.patch(f"/api/v1/invoices/{inv_id}", json={"fields": {"vendor": "x"}}).status_code == 403


def test_content_must_match_extension(api):
    a, _ = api
    assert a.post("/api/v1/invoices/upload", files={"file": ("fake.png", b"%PDF-1.4 not a png", "image/png")}).status_code == 415
    assert a.post("/api/v1/invoices/upload", files={"file": ("fake.pdf", b"\x89PNG\r\n\x1a\n....", "application/pdf")}).status_code == 415


def test_nothing_is_stored_when_ocr_is_unavailable_or_storage_fails(api, settings, monkeypatch):
    a, _ = api
    import cv2
    import numpy as np
    image = np.full((400, 600, 3), 255, dtype=np.uint8)
    cv2.putText(image, "Invoice No: SCAN-1", (20, 100), cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 0, 0), 2)
    png = cv2.imencode(".png", image)[1].tobytes()
    before = set(p.name for p in (settings.DATA_DIR / "invoices").glob("*")) if (settings.DATA_DIR / "invoices").exists() else set()

    class Unavailable:
        def recognize_document(self, pages):
            from app.services.invoice_ocr_service import InvoiceOCRUnavailableError
            raise InvoiceOCRUnavailableError("missing")
    monkeypatch.setattr(invoices, "InvoiceOCRService", lambda: Unavailable())
    r = a.post("/api/v1/invoices/upload", files={"file": ("scan.png", png, "image/png")})
    assert r.status_code == 503 and "text layer" in r.json()["message"]

    def broken_save(record, settings):
        raise OSError("disk full")
    monkeypatch.setattr(invoice_store, "save", broken_save)
    r = a.post("/api/v1/invoices/upload", files={"file": ("ok.pdf", _pdf(_invoice_lines(number="DISK-1")), "application/pdf")})
    assert r.status_code == 422 and "Nothing was saved" in r.json()["message"]
    after = set(p.name for p in (settings.DATA_DIR / "invoices").glob("*"))
    assert after == before  # no orphaned original, no temporary file, no record


def test_ocr_status_is_reported(api):
    a, _ = api
    status = a.get("/api/v1/invoices/ocr-status").json()
    assert set(status) >= {"available", "engine", "pdf_text_layer", "reason"} and status["pdf_text_layer"] is True
